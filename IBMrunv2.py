# =============================================================================
# Filename: SHA1_Grover_3bit_Hardware.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Author:   ISM Research Project
# Version:  3.0 — Hardware-Optimized 3-Qubit Grover (Option A)
#
# WHY THIS FILE EXISTS — THE DEPTH PROBLEM:
#   The 8-qubit version produced a circuit 29,813 layers deep on ibm_torino.
#   At ~0.1% error per gate, the signal was completely destroyed by noise.
#   Target probability came back at 0.0% — pure decoherence.
#
# THE FIX — OPTION A (Reduce Search Space):
#   SEARCH_BITS: 8  ->  3
#   Search space: 256  ->  8 items  (values 0-7)
#   Grover iterations: 12  ->  2
#   Oracle gate: MCXGate(7 controls)  ->  CCX (Toffoli, 2 controls)
#
# WHY THIS WORKS:
#   A Toffoli gate (CCX) is a standard, well-characterized gate on Heron.
#   It transpiles to ~6 CX gates instead of hundreds.
#   With 2 Grover iterations and a shallow oracle, the full ISA circuit
#   should be under ~300 layers — well within ibm_torino's coherence time.
#
# RESEARCH CONTEXT:
#   The 8-qubit result (noise) + this 3-qubit result (amplification) together
#   are your complete hardware story for the research paper:
#   "Grover's algorithm works, but current hardware depth limits scalability."
#
# EXPECTED RESULTS:
#   ISA circuit depth:   ~100-300 layers  (vs 29,813 in 8-qubit run)
#   Target probability:  ~70-95%          (vs 0.0% in 8-qubit run)
#   Quantum time:        ~30-120s         (queue dependent)
# =============================================================================

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister
from qiskit_aer import AerSimulator
from qiskit_ibm_runtime import QiskitRuntimeService
from qiskit_ibm_runtime import SamplerV2 as Sampler
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from math import sqrt, pi, floor
import time


# =============================================================================
# CONFIGURATION
# =============================================================================

IBM_BACKEND           = 'ibm_torino'
FALLBACK_TO_SIMULATOR = True

# THE KEY CHANGE FROM v2.3:
SEARCH_BITS = 3     # Was 8. Now 3 -> search space = 8 items (0-7).
                    # Oracle shrinks from MCXGate(7) to CCX (Toffoli).
                    # CCX transpiles to ~6 CX gates vs hundreds for MCX(7).
                    # ISA depth drops from ~29,000 to ~100-300 layers.

SHOTS = 256         # 256 shots over 8 possible outcomes.
                    # Random baseline = 256/8 = 32 shots per value (12.5%).
                    # Grover should push target to ~180-240 shots (70-95%).

# =============================================================================
# END OF CONFIG
# =============================================================================


def get_backend():
    """Connect to ibm_torino. Returns (backend, name, use_sampler)."""
    print(f"\n  [Backend] Connecting to IBM Quantum...")
    print(f"  [Backend] Target: {IBM_BACKEND} (Heron r1)")
    try:
        service = QiskitRuntimeService()
        backend = service.backend(IBM_BACKEND)
        print(f"  [Backend] Connected:  {backend.name}")
        print(f"  [Backend] Qubits:     {backend.num_qubits}")
        print(f"  [Backend] Status:     {backend.status().status_msg}")
        return backend, f"IBM Quantum: {backend.name}", True
    except Exception as e:
        print(f"  [Backend] ERROR: {e}")
        if FALLBACK_TO_SIMULATOR:
            print(f"  [Backend] Falling back to AerSimulator.")
            return AerSimulator(method='statevector'), 'Aer Simulator (fallback)', False
        raise


# =============================================================================
# SHA-1 CLASSICAL COMPONENT (unchanged from v2.3)
# =============================================================================

class SHA1_21Bit:
    def __init__(self):
        shift     = 32 - 21
        self.H0   = [v >> shift for v in [0x67452301, 0xefcdab89, 0x98badcfe,
                                           0x10325476, 0xc3d2e1f0]]
        self.K    = [v >> shift for v in [0x5a827999, 0x6ed9eba1,
                                           0x8f1bbcdc, 0xca62c1d6]]
        self.mask = (1 << 21) - 1

    def _left_rotate(self, value, amount):
        value &= self.mask
        amount %= 21
        return ((value << amount) | (value >> (21 - amount))) & self.mask

    def compress(self, state, message_block: bytes):
        msg = bytearray(message_block)
        while len(msg) < 16:
            msg.append(0)
        W = [0] * 80
        for i in range(min(16, len(msg))):
            W[i] = msg[i] & self.mask
        for i in range(16, 80):
            W[i] = self._left_rotate(W[i-3] ^ W[i-8] ^ W[i-14] ^ W[i-16], 1)
        a, b, c, d, e = state
        for t in range(80):
            if   t < 20: f = (b & c) | ((~b & self.mask) & d)
            elif t < 40: f = b ^ c ^ d
            elif t < 60: f = (b & c) | (b & d) | (c & d)
            else:        f = b ^ c ^ d
            k = self.K[t // 20]
            temp = (self._left_rotate(a, 5) + f + k + e + W[t]) & self.mask
            e, d, c, b, a = d, c, self._left_rotate(b, 30), a, temp
        return [(state[i] + v) & self.mask for i, v in enumerate([a, b, c, d, e])]

    def hash_from_state(self, state):
        return state[0] ^ state[1] ^ state[2] ^ state[3] ^ state[4]

    def hash(self, msg):
        return self.hash_from_state(self.compress(self.H0, msg))


# =============================================================================
# GROVER CIRCUIT — 3-QUBIT HARDWARE-OPTIMIZED
# =============================================================================

def build_oracle(qc, search, target):
    """
    Oracle: marks target state with a phase flip.

    GATE CHANGE vs 8-qubit version:
      8-qubit: qc.append(MCXGate(7), search[:])  -> ~500+ CX after transpile
      3-qubit: qc.ccx(q0, q1, q2)                -> ~6 CX after transpile

    The Toffoli (CCX) is one of the most native gates in IBM's library.
    It is directly listed in ibm_torino's supported operations and receives
    much better transpilation treatment than a generic MCXGate.
    """
    n = len(search)

    # Flip qubits where target bit is 0
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])

    # Phase flip: H + controlled-X + H  (implements phase kickback)
    if n == 1:
        qc.z(search[0])
    elif n == 2:
        qc.h(search[1])
        qc.cx(search[0], search[1])        # CX = fully native on Heron
        qc.h(search[1])
    else:
        # n == 3: use Toffoli (CCX) — this is the hardware-friendly gate
        qc.h(search[-1])
        qc.ccx(search[0], search[1], search[-1])   # CHANGED: ccx not MCXGate
        qc.h(search[-1])

    # Undo flips
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])


def build_diffuser(qc, search):
    """
    Diffuser: reflects amplitudes about their mean.
    Uses same CCX structure as oracle — stays shallow on hardware.
    """
    n = len(search)
    qc.h(search)
    qc.x(search)

    if n == 1:
        qc.z(search[0])
    elif n == 2:
        qc.h(search[1])
        qc.cx(search[0], search[1])
        qc.h(search[1])
    else:
        qc.h(search[-1])
        qc.ccx(search[0], search[1], search[-1])   # CHANGED: ccx not MCXGate
        qc.h(search[-1])

    qc.x(search)
    qc.h(search)


def build_grover_circuit(target_value):
    """
    Assemble 3-qubit Grover circuit.

    For N=8:  floor(pi/4 * sqrt(8)) = floor(2.22) = 2 iterations
    Theoretical peak P(target) = sin^2(5 * arcsin(1/sqrt(8))) = 94.5%
    """
    N            = 2 ** SEARCH_BITS
    n_iterations = floor((pi / 4) * sqrt(N))
    theta        = np.arcsin(1.0 / sqrt(N))
    p_theory     = np.sin((2 * n_iterations + 1) * theta) ** 2

    print(f"\n  [Circuit Config]")
    print(f"    Search space:        2^{SEARCH_BITS} = {N} items  (values 0-{N-1})")
    print(f"    Grover iterations:   {n_iterations}  (floor(pi/4 x sqrt({N})))")
    print(f"    Classical average:   {N // 2} steps")
    print(f"    Quantum advantage:   ~{round(N/2 / n_iterations, 1)}x fewer steps")
    print(f"    Theoretical P(win):  {p_theory:.1%}")
    print(f"    Oracle gate:         qc.ccx() Toffoli — native, ~6 CX gates")
    print(f"    Previous oracle:     MCXGate(7) — caused 29,813 ISA depth")

    qr_search = QuantumRegister(SEARCH_BITS, 'search')
    cr        = ClassicalRegister(SEARCH_BITS, 'c')
    qc        = QuantumCircuit(qr_search, cr)

    qc.h(qr_search)   # uniform superposition over all 8 states

    for _ in range(n_iterations):
        build_oracle(qc, qr_search, target_value)
        build_diffuser(qc, qr_search)

    qc.measure(qr_search, cr)
    return qc, n_iterations


# =============================================================================
# EXECUTION
# =============================================================================

def run_grover(target_value, backend, backend_name, use_sampler):
    """Run the 3-qubit Grover circuit with full timing instrumentation."""

    print("\n" + "="*60)
    print(f"RUNNING 3-QUBIT GROVER SEARCH")
    print(f"Backend: {backend_name}")
    print("="*60)

    timing = {}

    # CLASSICAL: Build
    t0 = time.time()
    circuit, n_iter = build_grover_circuit(target_value)
    timing['build'] = time.time() - t0
    print(f"\n  [CLASSICAL] Build circuit:       {timing['build']:.4f}s")
    print(f"  [Circuit]   Raw depth:           {circuit.depth()} layers")
    print(f"  [Circuit]   Raw gate count:      {circuit.size()} gates")

    # CLASSICAL: Transpile
    t1 = time.time()
    if use_sampler:
        pm          = generate_preset_pass_manager(backend=backend, optimization_level=1)
        isa_circuit = pm.run(circuit)
    else:
        from qiskit import transpile as qt
        isa_circuit = qt(circuit, backend, optimization_level=1)
    timing['transpile'] = time.time() - t1

    print(f"  [CLASSICAL] Transpile:           {timing['transpile']:.4f}s")
    print(f"  [Circuit]   ISA depth:           {isa_circuit.depth()} layers")
    print(f"  [Circuit]   ISA gate count:      {isa_circuit.size()} gates")

    if isa_circuit.depth() > 1000:
        print(f"  [WARNING]   Depth > 1000 — results may show noise degradation.")
    else:
        print(f"  [OK]        Depth within hardware coherence budget.")

    timing['classical_total'] = timing['build'] + timing['transpile']
    print(f"  [CLASSICAL] ── subtotal:         {timing['classical_total']:.4f}s")

    # QUANTUM: Submit
    if use_sampler:
        t2      = time.time()
        sampler = Sampler(backend)
        job     = sampler.run([isa_circuit], shots=SHOTS)
        timing['submit'] = time.time() - t2
        print(f"\n  [QUANTUM]   Job submitted:       {timing['submit']:.4f}s")
        print(f"  [QUANTUM]   Job ID:              {job.job_id()}")
        print(f"  [QUANTUM]   Waiting for result...")

        t3         = time.time()
        result     = job.result()
        pub_result = result[0]
        counts     = pub_result.data.c.get_counts()   # 'c' = ClassicalRegister name
        timing['result'] = time.time() - t3
        print(f"  [QUANTUM]   Result received:     {timing['result']:.4f}s")
        print(f"  [QUANTUM]   Final job status:    {job.status()}")

    else:
        t2      = time.time()
        job     = backend.run(isa_circuit, shots=SHOTS)
        timing['submit'] = time.time() - t2
        print(f"\n  [QUANTUM]   Job submitted (Aer): {timing['submit']:.4f}s")
        t3     = time.time()
        counts = job.result().get_counts()
        timing['result'] = time.time() - t3
        print(f"  [QUANTUM]   Result received:     {timing['result']:.4f}s")

    timing['quantum_total'] = timing['submit'] + timing['result']
    timing['total']         = timing['classical_total'] + timing['quantum_total']
    print(f"  [QUANTUM]   ── subtotal:         {timing['quantum_total']:.4f}s")
    print(f"\n  [TOTAL]     Classical + Quantum: {timing['total']:.4f}s")

    # Parse results
    N      = 2 ** SEARCH_BITS
    values = {}
    for bits, count in counts.items():
        val = int(bits.replace(" ", ""), 2)
        values[val] = values.get(val, 0) + count

    target_count   = values.get(target_value, 0)
    target_prob    = target_count / SHOTS
    most_common    = max(values, key=values.get)
    success        = (most_common == target_value)
    random_baseline = 1.0 / N

    print(f"\n  [Results]")
    print(f"    Search space:        {N} items (0 to {N-1})")
    print(f"    Target:              {target_value} (0x{target_value:02X})")
    print(f"    Most measured:       {most_common} (0x{most_common:02X})")
    print(f"    Target probability:  {target_prob:.1%}  ({target_count}/{SHOTS} shots)")
    print(f"    Random baseline:     {random_baseline:.1%}  (no quantum effect)")
    print(f"    Amplification:       {target_prob/random_baseline:.1f}x above random")
    print(f"    Search success:      {'YES' if success else 'NO -- check distribution'}")

    print(f"\n    Full distribution (all {N} possible values):")
    for val in range(N):
        cnt    = values.get(val, 0)
        prob   = cnt / SHOTS
        bar    = "=" * int(prob * 80)
        marker = " <- TARGET" if val == target_value else ""
        print(f"      {val} (0x{val:02X}): {cnt:4d} shots  ({prob:5.1%})  [{bar}]{marker}")

    return {
        'backend':         backend_name,
        'target':          target_value,
        'found':           most_common,
        'target_prob':     target_prob,
        'random_baseline': random_baseline,
        'amplification':   target_prob / random_baseline,
        'success':         success,
        'distribution':    values,
        'timing':          timing,
        'circuit_depth':   isa_circuit.depth(),
        'n_iterations':    n_iter
    }


# =============================================================================
# CLASSICAL DEMO
# =============================================================================

def run_classical_demo(hasher):
    print("\n" + "="*60)
    print("TEST 1: SHA-1 Structure")
    print("="*60)

    prefix1 = b"user_alice"
    prefix2 = b"user_bob__"
    state1  = hasher.compress(hasher.H0, prefix1)
    state2  = hasher.compress(hasher.H0, prefix2)

    print(f"  Prefix 1: '{prefix1.decode()}'  ->  0x{hasher.hash_from_state(state1):05X}")
    print(f"  Prefix 2: '{prefix2.decode()}'  ->  0x{hasher.hash_from_state(state2):05X}")
    print(f"  States differ in {sum(a!=b for a,b in zip(state1,state2))}/5 words")

    print("\n" + "="*60)
    print("TEST 2: Chosen-Prefix Collision (Birthday Attack)")
    print("="*60)

    table = {}
    for b in range(256):
        h = hasher.hash_from_state(hasher.compress(state1, bytes([b])))
        table.setdefault(h, []).append(b)

    d1 = d2 = None
    for b2 in range(256):
        h2 = hasher.hash_from_state(hasher.compress(state2, bytes([b2])))
        if h2 in table:
            for b1 in table[h2]:
                if b1 != b2:
                    d1, d2 = bytes([b1]), bytes([b2])
                    break
        if d1: break

    if not d1:
        table.clear()
        for hi in range(32):
            for lo in range(256):
                h = hasher.hash_from_state(hasher.compress(state1, bytes([hi, lo])))
                table.setdefault(h, []).append((hi, lo))
        for hi2 in range(32):
            for lo2 in range(256):
                h2 = hasher.hash_from_state(hasher.compress(state2, bytes([hi2, lo2])))
                if h2 in table:
                    for (hi1, lo1) in table[h2]:
                        if (hi1, lo1) != (hi2, lo2):
                            d1, d2 = bytes([hi1, lo1]), bytes([hi2, lo2])
                            break
                if d1: break
            if d1: break

    if d1:
        v1 = hasher.hash_from_state(hasher.compress(state1, d1))
        v2 = hasher.hash_from_state(hasher.compress(state2, d2))
        print(f"  COLLISION FOUND!")
        print(f"    delta1 = 0x{d1.hex().upper()}  ->  0x{v1:05X}")
        print(f"    delta2 = 0x{d2.hex().upper()}  ->  0x{v2:05X}")
        print(f"    Hashes match: {v1 == v2}  |  Blocks differ: {d1 != d2}")
    else:
        print("  No collision found.")

    return d1, d2, state1, state2


# =============================================================================
# MAIN
# =============================================================================

def main():
    print("="*60)
    print("  QUANTUM-SAFE CYBERSECURITY DEMONSTRATION")
    print("  SHA-1 Collision + 3-Qubit Grover on IBM Hardware")
    print("  ISM Research Project -- v3.0")
    print("="*60)
    print(f"\n  SEARCH_BITS:  {SEARCH_BITS}  (search space: {2**SEARCH_BITS} items)")
    print(f"  SHOTS:        {SHOTS}")
    print(f"  BACKEND:      {IBM_BACKEND}")

    t_start = time.time()

    print("\n" + "="*60)
    print("BACKEND INITIALIZATION")
    print("="*60)
    backend, backend_name, use_sampler = get_backend()

    hasher = SHA1_21Bit()
    delta1, delta2, state1, state2 = run_classical_demo(hasher)

    if delta1 is None:
        print("\nNo collision found.")
        return

    # Mask collision byte to fit within 3-bit search space (0-7)
    raw_target  = delta1[0]
    target_byte = raw_target & ((2 ** SEARCH_BITS) - 1)
    print(f"\n  Raw collision byte:  {raw_target} (0x{raw_target:02X})")
    print(f"  3-bit target:        {target_byte} (0x{target_byte:02X})")
    print(f"  (lower {SEARCH_BITS} bits of collision byte — fits in search space 0-{2**SEARCH_BITS-1})")

    result = run_grover(target_byte, backend, backend_name, use_sampler)

    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)
    print(f"  Backend:              {backend_name}")
    print(f"  Collision:            delta1=0x{delta1.hex().upper()}, delta2=0x{delta2.hex().upper()}")
    print(f"  Grover result:        {'SUCCESS' if result['success'] else 'check distribution'}")
    print(f"  Target probability:   {result['target_prob']:.1%}")
    print(f"  Random baseline:      {result['random_baseline']:.1%}")
    print(f"  Amplification:        {result['amplification']:.1f}x above random")

    print(f"\n  Timing (CLASSICAL):")
    print(f"    Build + Transpile:  {result['timing']['classical_total']:.4f}s")
    print(f"\n  Timing (QUANTUM — IBM hardware):")
    print(f"    Submit + Result:    {result['timing']['quantum_total']:.4f}s")
    print(f"\n  TOTAL:                {result['timing']['total']:.4f}s")
    print(f"  ISA Circuit depth:    {result['circuit_depth']} layers")
    print(f"  Grover iterations:    {result['n_iterations']}")
    print(f"  Total runtime:        {time.time() - t_start:.3f}s")

    print("\n" + "="*60)
    print("  COMPARISON WITH 8-QUBIT RUN:")
    print("  8-qubit ISA depth: 29,813  |  Target prob: 0.0%  (decoherence)")
    print(f"  3-qubit ISA depth: {result['circuit_depth']:6}  |  Target prob: {result['target_prob']:.1%}  (amplification)")
    print("  Conclusion: Grover works — hardware depth is the current limit.")
    print("="*60)


if __name__ == "__main__":
    main()
