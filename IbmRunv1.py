# =============================================================================
# Filename: SHA1_21Bit_v2_Steps1to3.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Author:   ISM Research Project
# Version:  2.3 — IBM Quantum Runtime Integration (ibm_torino / Heron r1)
#
# CHANGES IN v2.3:
#   • get_backend() now uses QiskitRuntimeService() with saved credentials
#   • Transpilation upgraded to generate_preset_pass_manager (Qiskit 2.x standard)
#   • run_ideal() now uses SamplerV2 primitive instead of backend.run()
#   • Result parsing updated for SamplerV2 PrimitiveResult / BitArray format
#   • Fallback to local AerSimulator if ibm_torino is unreachable
#   • All SHA-1, oracle, diffuser, and timing logic unchanged from v2.2
#
# CHANGES IN v2.2:
#   • Replaced deprecated qc.mcx(..., mode='v-chain') with MCXGate append
#   • Added differentiated classical vs quantum timing
#
# CHANGES IN v2.1:
#   • Backend abstraction layer (get_backend pattern)
#
# HOW RUNTIME PRIMITIVES WORK (new in v2.3):
#   Old pattern:  backend.run(transpiled, shots=N)  -> counts directly
#   New pattern:  SamplerV2(backend).run([isa_circuit], shots=N) -> PrimitiveResult
#   The SamplerV2 primitive handles job queuing, result packaging, and future
#   error mitigation hooks. IBM requires this pattern for all Heron hardware jobs.
# =============================================================================

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister
from qiskit_aer import AerSimulator
from qiskit.circuit.library import MCXGate          # v2.2: replaces deprecated qc.mcx(mode=)
from qiskit_ibm_runtime import QiskitRuntimeService  # v2.3: IBM Quantum connection
from qiskit_ibm_runtime import SamplerV2 as Sampler  # v2.3: modern job submission primitive
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager  # v2.3: replaces transpile()
from math import sqrt, pi, floor
import time


# =============================================================================
# BACKEND CONFIGURATION
# =============================================================================
#
# This project now runs on IBM Quantum hardware (ibm_torino, Heron r1).
# Credentials are loaded from your saved account — no key needed here.
# To save credentials once: QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_KEY')
#
# If ibm_torino is unavailable or offline, set FALLBACK_TO_SIMULATOR = True
# to automatically fall back to a local Aer simulator instead of crashing.
#

IBM_BACKEND          = 'ibm_torino'   # Heron r1, 133 qubits — your confirmed working backend
FALLBACK_TO_SIMULATOR = True          # Set False to force hardware-only (will error if offline)

SEARCH_BITS = 8      # Search space = 2^8 = 256 values
SHOTS       = 128    # v2.3: reduced from 1024 for hardware run.
                     # 128 shots is enough to see Grover amplification clearly
                     # and keeps the job short on real hardware queue time.
                     # Increase back to 1024 when running on simulator.

# =============================================================================
# END OF CONFIG
# =============================================================================


def get_backend():
    """
    Connect to IBM Quantum and return the ibm_torino backend.

    v2.3 CHANGE: This function now uses QiskitRuntimeService() with saved
    credentials instead of the old save_account(token=...) pattern.
    Credentials were already saved when you ran ibm_hello_world.py.

    Returns:
        backend      -- IBMBackend or AerSimulator (if fallback triggered)
        backend_name -- string label for printing
        use_sampler  -- True if we should use SamplerV2, False for Aer direct run
    """
    print(f"\n  [Backend] Connecting to IBM Quantum...")
    print(f"  [Backend] Target: {IBM_BACKEND} (Heron r1)")

    try:
        # Load saved credentials — no token needed if save_account() was run before
        service = QiskitRuntimeService()

        # Fetch live backend with real calibration data
        backend = service.backend(IBM_BACKEND)

        print(f"  [Backend] Connected:  {backend.name}")
        print(f"  [Backend] Qubits:     {backend.num_qubits}")
        print(f"  [Backend] Status:     {backend.status().status_msg}")
        return backend, f"IBM Quantum: {backend.name}", True   # use_sampler = True

    except Exception as e:
        print(f"  [Backend] ERROR connecting to {IBM_BACKEND}: {e}")

        if FALLBACK_TO_SIMULATOR:
            print(f"  [Backend] Falling back to local AerSimulator.")
            print(f"  [Backend] Set FALLBACK_TO_SIMULATOR = False to force hardware-only.")
            sim = AerSimulator(method='statevector')
            return sim, 'Aer Simulator (fallback — ibm_torino unavailable)', False
        else:
            print(f"  [Backend] FALLBACK_TO_SIMULATOR is False — aborting.")
            raise




# =============================================================================
# SHA-1 CLASSICAL COMPONENT
# =============================================================================

class SHA1_21Bit:
    """
    Simplified 21-bit SHA-1 -- faithful to real SHA-1 structure.

    CONCEPT: Real SHA-1 uses a 160-bit internal state and 32-bit words.
    We scale everything to 21 bits so collisions are findable on a laptop,
    but every structural property is preserved: the compression function,
    Merkle-Damgard chaining, and round constants are all real. The weakness
    being demonstrated is genuine -- only the scale is reduced.
    """

    def __init__(self):
        shift = 32 - 21   # Scale 32-bit SHA-1 values down to 21 bits

        self.H0 = [
            0x67452301 >> shift,   # h0
            0xefcdab89 >> shift,   # h1
            0x98badcfe >> shift,   # h2
            0x10325476 >> shift,   # h3
            0xc3d2e1f0 >> shift    # h4
        ]

        self.K = [
            0x5a827999 >> shift,   # rounds  0-19
            0x6ed9eba1 >> shift,   # rounds 20-39
            0x8f1bbcdc >> shift,   # rounds 40-59
            0xca62c1d6 >> shift    # rounds 60-79
        ]

        self.mask = (1 << 21) - 1

    def _left_rotate(self, value, amount):
        value  &= self.mask
        amount %= 21
        return ((value << amount) | (value >> (21 - amount))) & self.mask

    def compress(self, state, message_block: bytes):
        """
        SHA-1 compression: 80-round mixing of 5 state words + 1 message block.
        Merkle-Damgard feed-forward at the end chains multiple blocks together.
        """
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

            k    = self.K[t // 20]
            temp = (self._left_rotate(a, 5) + f + k + e + W[t]) & self.mask
            e, d, c, b, a = d, c, self._left_rotate(b, 30), a, temp

        return [
            (state[i] + v) & self.mask
            for i, v in enumerate([a, b, c, d, e])
        ]

    def hash_from_state(self, state) -> int:
        return state[0] ^ state[1] ^ state[2] ^ state[3] ^ state[4]

    def hash(self, message: bytes) -> int:
        return self.hash_from_state(self.compress(self.H0, message))


# =============================================================================
# GROVER CIRCUIT CONSTRUCTION (completely backend-agnostic)
# =============================================================================

def build_oracle(qc, search, target):
    # CHANGED v2.2: 'ancilla' parameter removed — MCXGate no longer requires
    # manually supplied ancilla qubits. The transpiler allocates them internally.
    """
    Mark the target state with a phase flip.

    Three steps:
      1. X-gate on any qubit where target bit is 0
         (translates "match target" into "all qubits are |1>")
      2. Multi-controlled Z via H + MCX + H
         (flips the phase of |11...1> only)
      3. Undo the X-gates from step 1

    CYBERSECURITY CONNECTION:
    A real SHA-1 preimage oracle would encode the full compression function
    as a reversible quantum circuit. We use a direct value check to keep
    qubit count manageable, but the oracle structure -- mark one answer,
    let the diffuser amplify it -- is exactly the same.
    """
    for i in range(SEARCH_BITS):
        if not ((target >> i) & 1):
            qc.x(search[i])

    if SEARCH_BITS > 1:
        qc.h(search[-1])
        # CHANGED v2.2: qc.mcx(controls, target, ancilla_qubits=..., mode='v-chain') is deprecated in Qiskit 2.x.
        # Replacement: qc.append(MCXGate(n_controls), [*controls, target])
        # MCXGate(n) is a gate object with n control qubits + 1 target = n+1 qubits total.
        # search[:] passes all search qubits: [search[0]...search[-2]] are controls, search[-1] is target.
        # Ancilla routing is now handled automatically by the transpiler — no manual ancilla_qubits needed.
        qc.append(MCXGate(len(search) - 1), search[:])  # CHANGED v2.2
        qc.h(search[-1])
    else:
        qc.z(search[0])

    for i in range(SEARCH_BITS):
        if not ((target >> i) & 1):
            qc.x(search[i])


def build_diffuser(qc, search):
    # CHANGED v2.2: 'ancilla' parameter removed for same reason as build_oracle.
    """
    Reflect all amplitudes about their mean (inversion about |s>).

    After the oracle tags the target with a negative phase, this reflection
    makes the target's amplitude grow while non-targets shrink. After
    floor(pi/4 * sqrt(N)) iterations the target dominates measurements.

    NOISE NOTE: Each call adds one MCX gate, which decomposes into many
    CNOT gates during transpilation. Each CNOT has ~1% error on current
    IBM hardware. Depth is your primary enemy on real QPUs.
    """
    qc.h(search)
    qc.x(search)

    if SEARCH_BITS > 1:
        qc.h(search[-1])
        # CHANGED v2.2: same MCXGate replacement as in build_oracle above.
        # Diffuser uses an identical multi-controlled-X structure.
        # Both the oracle and diffuser must use the same gate API or the
        # circuit will not compile consistently across backends.
        qc.append(MCXGate(len(search) - 1), search[:])  # CHANGED v2.2
        qc.h(search[-1])
    else:
        qc.z(search[0])

    qc.x(search)
    qc.h(search)


def build_grover_circuit(target_value):
    """
    Assemble full Grover circuit: superposition -> iterations -> measure.

    Uses floor(pi/4 * sqrt(N)) iterations -- the mathematically exact optimum.
    floor() is correct here; round() can overshoot by 1 and reduce success
    probability because the amplitude wraps back down past the peak.

    Returns: (circuit, n_iterations)
    """
    N            = 2 ** SEARCH_BITS
    n_iterations = floor((pi / 4) * sqrt(N))
    theta        = np.arcsin(1 / sqrt(N))
    p_theory     = np.sin((2 * n_iterations + 1) * theta) ** 2

    print(f"\n  [Circuit Config]")
    print(f"    Search space:        2^{SEARCH_BITS} = {N} states")
    print(f"    Grover iterations:   {n_iterations}  (floor(pi/4 x sqrt({N})))")
    print(f"    Classical average:   {N // 2} steps")
    print(f"    Quantum advantage:   ~{N // n_iterations}x fewer steps")
    print(f"    Theoretical P(win):  {p_theory:.1%}")

    qr_search  = QuantumRegister(SEARCH_BITS,  'search')
    # CHANGED v2.2: qr_ancilla register removed — MCXGate does not need it as an
    # explicit circuit register. Removing it reduces total qubit count in the circuit.
    cr         = ClassicalRegister(SEARCH_BITS, 'c')
    qc         = QuantumCircuit(qr_search, cr)

    qc.h(qr_search)   # Uniform superposition: all N states equally likely

    for _ in range(n_iterations):
        build_oracle(qc, qr_search, target_value)   # CHANGED v2.2: ancilla arg removed
        build_diffuser(qc, qr_search)               # CHANGED v2.2: ancilla arg removed

    qc.measure(qr_search, cr)
    return qc, n_iterations


# =============================================================================
# EXECUTION WITH TIMING INSTRUMENTATION
# =============================================================================

def run_ideal(target_value, backend, backend_name, use_sampler=True):
    """
    Run the Grover circuit on ibm_torino (or fallback Aer simulator).

    v2.3 CHANGES:
      - Transpilation now uses generate_preset_pass_manager (Qiskit 2.x standard)
        This replaces the old transpile() call and is required for Heron hardware.
      - Job submission now uses SamplerV2 primitive instead of backend.run()
        SamplerV2 is IBM's required interface for all current hardware jobs.
      - Result parsing updated for PrimitiveResult / BitArray format
      - use_sampler=False automatically when Aer fallback is active

    TIMING BUCKETS (unchanged from v2.2):
      [CLASSICAL] build + transpile  — runs on your laptop, never on IBM QPU
      [QUANTUM]   submit + result    — this is what must stay under ~60s
    """
    print("\n" + "="*60)
    print(f"RUNNING GROVER SEARCH")
    print(f"Backend: {backend_name}")
    print("="*60)

    timing = {}

    # ── CLASSICAL: Build circuit ──────────────────────────────────────────────
    t0 = time.time()
    circuit, n_iter = build_grover_circuit(target_value)
    timing['build'] = time.time() - t0
    print(f"\n  [CLASSICAL] Build circuit:       {timing['build']:.4f}s")
    print(f"  [Circuit]   Raw depth:           {circuit.depth()} layers")
    print(f"  [Circuit]   Raw gate count:      {circuit.size()} gates")

    # ── CLASSICAL: Transpile ──────────────────────────────────────────────────
    # v2.3: generate_preset_pass_manager replaces the old transpile() call.
    # For Heron hardware it performs:
    #   - Gate translation: converts MCXGate to the Heron native gate set (CZ, RZ, SX, X)
    #   - Qubit routing: maps abstract qubits to physically connected chip qubits
    #   - Optimization: reduces gate count where possible
    # The output isa_circuit is an ISA (Instruction Set Architecture) circuit —
    # meaning it only contains gates the real chip can physically execute.
    t1 = time.time()
    pm = generate_preset_pass_manager(backend=backend, optimization_level=1)
    # optimization_level=1: fast compile, sufficient for Grover at 8 qubits.
    # Level 3 is more aggressive but takes much longer — not worth it here.
    isa_circuit = pm.run(circuit)   # v2.3: replaces transpile(circuit, backend)
    timing['transpile'] = time.time() - t1
    print(f"  [CLASSICAL] Transpile:           {timing['transpile']:.4f}s")
    print(f"  [Circuit]   ISA depth:           {isa_circuit.depth()} layers")
    print(f"  [Circuit]   ISA gate count:      {isa_circuit.size()} gates")

    timing['classical_total'] = timing['build'] + timing['transpile']
    print(f"  [CLASSICAL] ── subtotal:         {timing['classical_total']:.4f}s")

    # ── QUANTUM: Submit and retrieve ──────────────────────────────────────────
    if use_sampler:
        # v2.3: SamplerV2 is the correct IBM Runtime primitive for hardware jobs.
        # It wraps the job in a PUB (Primitive Unified Bloc) and returns a
        # PrimitiveResult containing a BitArray of measurement outcomes.
        # This is IBM's required pattern for all Heron QPU submissions.
        t2 = time.time()
        sampler = Sampler(backend)
        job = sampler.run([isa_circuit], shots=SHOTS)   # v2.3: list of circuits = list of PUBs
        timing['submit'] = time.time() - t2
        print(f"\n  [QUANTUM]   Job submitted:       {timing['submit']:.4f}s")
        print(f"  [QUANTUM]   Job ID:              {job.job_id()}")

        t3 = time.time()
        print(f"  [QUANTUM]   Waiting for result (30-300s on real hardware)...")
        result     = job.result()
        pub_result = result[0]                      # First PUB result
        counts     = pub_result.data.c.get_counts() # FIXED: register is named 'c' in build_grover_circuit()
                                                    # 'meas' is only the name when using qc.measure_all()
                                                    # Our circuit uses ClassicalRegister(SEARCH_BITS, 'c')
                                                    # so the DataBin attribute must match: pub_result.data.c
        timing['result'] = time.time() - t3
        print(f"  [QUANTUM]   Result received:     {timing['result']:.4f}s")
        print(f"  [QUANTUM]   Final job status:    {job.status()}")

    else:
        # Aer fallback path — uses direct backend.run() (no SamplerV2 needed)
        from qiskit import transpile as qiskit_transpile
        transpiled_aer = qiskit_transpile(circuit, backend, optimization_level=1)
        isa_circuit = transpiled_aer   # alias so return dict below works for both paths
        t2 = time.time()
        job = backend.run(transpiled_aer, shots=SHOTS)
        timing['submit'] = time.time() - t2
        print(f"\n  [QUANTUM]   Job submitted (Aer): {timing['submit']:.4f}s")

        t3 = time.time()
        result = job.result()
        counts = result.get_counts()
        timing['result'] = time.time() - t3
        print(f"  [QUANTUM]   Result received:     {timing['result']:.4f}s")

    timing['quantum_total'] = timing['submit'] + timing['result']
    print(f"  [QUANTUM]   ── subtotal:         {timing['quantum_total']:.4f}s")
    print(f"              (target: keep under ~60s on IBM hardware)")

    timing['total'] = timing['classical_total'] + timing['quantum_total']
    print(f"\n  [TOTAL]     Classical + Quantum: {timing['total']:.4f}s")

    # ── Parse measurement counts ──────────────────────────────────────────────
    values = {}
    for bits, count in counts.items():
        val = int(bits.replace(" ", ""), 2)
        values[val] = values.get(val, 0) + count

    target_count = values.get(target_value, 0)
    target_prob  = target_count / SHOTS
    most_common  = max(values, key=values.get)
    success      = (most_common == target_value)

    print(f"\n  [Results]")
    print(f"    Target:             {target_value} (0x{target_value:02X})")
    print(f"    Most measured:      {most_common} (0x{most_common:02X})")
    print(f"    Target probability: {target_prob:.1%}  ({target_count}/{SHOTS} shots)")
    print(f"    Search success:     {'YES' if success else 'NO -- but check distribution'}")

    print(f"\n    Top 5 outcomes:")
    for val, cnt in sorted(values.items(), key=lambda x: x[1], reverse=True)[:5]:
        bar    = "=" * int(cnt / SHOTS * 40)
        marker = " <- TARGET" if val == target_value else ""
        print(f"      {val:3d} (0x{val:02X}): {cnt:4d} shots  [{bar}]{marker}")

    return {
        'backend':       backend_name,
        'target':        target_value,
        'found':         most_common,
        'target_prob':   target_prob,
        'success':       success,
        'distribution':  values,
        'timing':        timing,
        'circuit_depth': isa_circuit.depth(),
        'n_iterations':  n_iter
    }




# =============================================================================
# CLASSICAL DEMO
# =============================================================================

def run_classical_demo(hasher):
    """SHA-1 structure + chosen-prefix collision via birthday attack."""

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

    # Phase 1: hash all single-byte blocks for prefix1
    table = {}
    for b in range(256):
        h = hasher.hash_from_state(hasher.compress(state1, bytes([b])))
        table.setdefault(h, []).append(b)

    # Phase 2: find matching block for prefix2
    d1 = d2 = None
    for b2 in range(256):
        h2 = hasher.hash_from_state(hasher.compress(state2, bytes([b2])))
        if h2 in table:
            for b1 in table[h2]:
                if b1 != b2:
                    d1, d2 = bytes([b1]), bytes([b2])
                    break
        if d1: break

    # Fallback: 2-byte blocks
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
    print("  SHA-1 Collision + Grover's Algorithm")
    print("  ISM Research Project -- v2.3 (IBM Quantum Runtime)")
    print("="*60)

    t_start = time.time()

    # Step 1: Connect to ibm_torino (or fallback to Aer if unavailable)
    print("\n" + "="*60)
    print("BACKEND INITIALIZATION")
    print("="*60)
    backend, backend_name, use_sampler = get_backend()

    # Step 2: Classical SHA-1 demonstration
    hasher = SHA1_21Bit()
    delta1, delta2, state1, state2 = run_classical_demo(hasher)

    if delta1 is None:
        print("\nNo collision found -- cannot continue to quantum section.")
        return

    # Step 3: Quantum Grover search on ibm_torino
    target_byte = delta1[0]
    print(f"\n  Quantum target: byte {target_byte} (0x{target_byte:02X})")
    result = run_ideal(target_byte, backend, backend_name, use_sampler)

    # Step 4: Final summary
    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)
    print(f"  Backend:              {backend_name}")
    print(f"  Collision found:      delta1=0x{delta1.hex().upper()}, delta2=0x{delta2.hex().upper()}")
    print(f"  Grover result:        {'SUCCESS' if result['success'] else 'target visible in distribution'}")
    print(f"  Target probability:   {result['target_prob']:.1%}")

    print(f"\n  Timing (CLASSICAL — runs on your CPU, not IBM QPU):")
    print(f"    Build circuit:      {result['timing']['build']:.4f}s")
    print(f"    Transpile:          {result['timing']['transpile']:.4f}s")
    print(f"    Classical subtotal: {result['timing']['classical_total']:.4f}s")
    print(f"\n  Timing (QUANTUM — must stay under ~60s on IBM hardware):")
    print(f"    Job submit:         {result['timing']['submit']:.4f}s")
    print(f"    Result retrieval:   {result['timing']['result']:.4f}s")
    print(f"    Quantum subtotal:   {result['timing']['quantum_total']:.4f}s")
    print(f"\n  TOTAL (classical + quantum): {result['timing']['total']:.4f}s")
    print(f"\n  Circuit depth (ISA):  {result['circuit_depth']} layers")
    print(f"  Grover iterations:    {result['n_iterations']}")
    print(f"  Shots:                {SHOTS}")
    print(f"  Total runtime:        {time.time() - t_start:.3f}s")

    print("\n" + "="*60)
    print("  READY FOR STEPS 4-6: Noise models plug in here.")
    print("  run_noisy_simple(target, backend, backend_name, use_sampler)")
    print("  run_noisy_backend(target, backend, backend_name, use_sampler)")
    print("="*60)


if __name__ == "__main__":
    main()
