# =============================================================================
# Filename: SHA1_21Bit_v2_Steps1to3.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Author:   ISM Research Project
# Version:  2.2 — MCX Fix + Differentiated Timing Logging
#
# CHANGES IN v2.2:
#   • Replaced deprecated qc.mcx(..., ancilla_qubits=..., mode='v-chain') with
#     qc.append(MCXGate(n), qubits) — correct Qiskit 2.x API
#   • Added MCXGate to imports from qiskit.circuit.library
#   • Added differentiated timing: classical Python vs quantum circuit execution
#     so you can clearly see what needs to stay under ~1 min on IBM hardware
#
# CHANGES IN v2.1:
#   • Single config block controls ALL backend decisions
#   • get_backend() function returns the correct backend automatically
#   • Transpilation is now backend-aware (uses backend's native gates)
#   • run_ideal() no longer hardcodes AerSimulator — it calls get_backend()
#   • To switch to IBM Heron hardware: change MODE = 'simulator' to 'ibm_cloud'
#     and paste your API key. Nothing else in the code changes.
#
# HOW THE BACKEND ABSTRACTION WORKS:
#   Right now MODE = 'simulator' so get_backend() returns a local AerSimulator.
#   When you have IBM credentials, change MODE to 'ibm_cloud' and get_backend()
#   will authenticate, connect, and return the real Heron QPU instead.
#   Every function downstream (build, transpile, run) works identically either
#   way because they all receive a backend object — they don't care what's inside.
#   This pattern is called "dependency injection" in software engineering.
# =============================================================================

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator
from qiskit.circuit.library import MCXGate  # CHANGED v2.2: MCXGate imported directly; replaces deprecated qc.mcx(ancilla_qubits=, mode=) syntax removed in Qiskit 2.x
from math import sqrt, pi, floor
import time


# =============================================================================
# BACKEND CONFIGURATION — THIS IS THE ONLY SECTION YOU NEED TO CHANGE
# =============================================================================
#
# STEP A — Choose your execution mode:
#
#   'simulator'  -> Runs locally using Qiskit Aer. No internet, no account.
#                   Use this now.
#
#   'ibm_cloud'  -> Authenticates with IBM Quantum and runs on real hardware.
#                   Requires API key below. Use when you have credentials.
#
MODE = 'simulator'   # <-- CHANGE THIS LINE ONLY when switching to IBM hardware

#
# STEP B — IBM Quantum credentials (only needed when MODE = 'ibm_cloud'):
#
#   1. Create a free account at https://quantum.ibm.com
#   2. Click your profile icon -> "Copy API token"
#   3. Paste the token between the quotes on IBM_API_KEY below
#   4. Set IBM_BACKEND to the machine you want:
#        'ibm_torino'   (Heron r1, 133 qubits) -- recommended for this project
#        'ibm_brisbane' (Eagle r3, 127 qubits)
#        'ibm_kyiv'     (Eagle r3, 127 qubits)
#
IBM_API_KEY  = 'PASTE_YOUR_IBM_API_KEY_HERE'
IBM_INSTANCE = 'ibm-q/open/main'    # Free Open Plan path — do not change
IBM_BACKEND  = 'ibm_torino'         # Heron r1 -- swap name as needed

#
# STEP C — Simulation settings (used in both modes):
#
SEARCH_BITS  = 8                         # Search space = 2^8 = 256 values
# CHANGED v2.2: ANCILLA_BITS removed — MCXGate handles ancilla allocation internally.
SHOTS        = 1024                      # Measurement repetitions.
                                         # 1024 gives good stats and runs fast.
                                         # On real hardware keep this value low
                                         # since each shot costs queue time.

# =============================================================================
# END OF CONFIG — Nothing below needs to change when switching backends
# =============================================================================


def get_backend():
    """
    Return the correct backend based on the MODE setting above.

    CONCEPT — Why abstract the backend into its own function?
    ----------------------------------------------------------
    Every quantum circuit needs a target machine to run on. By putting ALL
    backend logic here, the rest of your code stays completely clean. The
    functions build_oracle(), run_ideal(), etc. each receive a 'backend'
    object as an argument. They call backend.run() the same way regardless
    of whether that object is a local simulator or an IBM quantum processor.

    Think of it like a universal power adapter: your laptop (the circuit)
    doesn't need to know whether the outlet is US or European -- the adapter
    (get_backend) handles that translation invisibly.

    RETURNS:
        backend       -- AerSimulator or IBMBackend object
        backend_name  -- human-readable string for logging
    """

    if MODE == 'simulator':
        # ── LOCAL SIMULATOR ──────────────────────────────────────────────────
        # AerSimulator tracks the exact quantum state vector.
        # method='statevector' is accurate for up to ~20 qubits.
        # For larger circuits use method='automatic' which picks the best
        # simulation strategy based on circuit structure.
        backend = AerSimulator(method='statevector')
        backend_name = 'Aer Statevector Simulator (local)'
        print(f"  [Backend] Mode:    LOCAL SIMULATOR")
        print(f"  [Backend] Engine:  {backend_name}")
        print(f"  [Backend] Status:  Ready — no credentials required")
        return backend, backend_name

    elif MODE == 'ibm_cloud':
        # ── IBM QUANTUM HARDWARE ─────────────────────────────────────────────
        # This block only runs when MODE = 'ibm_cloud'.
        # The import lives inside this block so the rest of the file runs
        # perfectly even if qiskit-ibm-runtime is not installed yet.
        try:
            from qiskit_ibm_runtime import QiskitRuntimeService

            print(f"  [Backend] Mode:    IBM QUANTUM HARDWARE")
            print(f"  [Backend] Target:  {IBM_BACKEND}")
            print(f"  [Backend] Authenticating with IBM Quantum...")

            # save_account writes credentials to disk so you only auth once.
            # After first run you can comment this line out if preferred.
            QiskitRuntimeService.save_account(
                channel='ibm_quantum',
                token=IBM_API_KEY,
                overwrite=True
            )

            service = QiskitRuntimeService(
                channel='ibm_quantum',
                instance=IBM_INSTANCE
            )

            # Fetches the live backend object which includes real-time
            # calibration: gate error rates, T1/T2 coherence times, qubit
            # connectivity map. This is what makes transpilation realistic.
            backend = service.backend(IBM_BACKEND)
            backend_name = f"IBM Quantum: {IBM_BACKEND}"

            print(f"  [Backend] Connected: {backend_name}")
            print(f"  [Backend] Qubits:    {backend.num_qubits}")
            print(f"  [Backend] Basis gates (sample): {backend.operation_names[:5]}")
            return backend, backend_name

        except ImportError:
            print("  [Backend] ERROR: qiskit-ibm-runtime package not found.")
            print("            Install it with:  pip install qiskit-ibm-runtime")
            print("            Falling back to local simulator.")
            return AerSimulator(method='statevector'), 'Aer Simulator (fallback)'

        except Exception as e:
            print(f"  [Backend] ERROR connecting to IBM Quantum:")
            print(f"            {e}")
            print(f"            Check your API key and IBM_INSTANCE path.")
            print(f"            Falling back to local simulator.")
            return AerSimulator(method='statevector'), f'Aer Simulator (fallback)'

    else:
        raise ValueError(f"Unknown MODE '{MODE}'. Choose 'simulator' or 'ibm_cloud'.")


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

def run_ideal(target_value, backend, backend_name):
    """
    Run the Grover circuit on the provided backend with full timing.

    KEY CHANGE FROM v2.0:
    This function no longer creates its own AerSimulator(). It receives
    whatever backend get_backend() returned. This means:
      - Simulator mode: same fast local execution as before
      - IBM mode: same function submits to real hardware automatically
      - You can call run_ideal() in a loop with different backends and
        compare results directly -- that IS your experiment.

    TIMING INSIGHT:
    The four timing phases will look very different on simulator vs hardware:
      Phase          | Simulator  | IBM Hardware
      ───────────────────────────────────────────
      Build          | ~0.01s     | ~0.01s  (always local)
      Transpile      | ~0.5s      | ~2-5s   (routing to chip topology)
      Submit         | ~0.001s    | ~0.1s   (network + queue entry)
      Result         | ~0.5s      | ~30-300s (queue wait + execution)

    That gap between simulator and hardware result time IS your data on
    quantum readiness -- real machines spend most of their time queuing.
    """
    print("\n" + "="*60)
    print(f"RUNNING GROVER SEARCH")
    print(f"Backend: {backend_name}")
    print("="*60)

    # CHANGED v2.2: timing now split into two buckets:
    #   t_classical = time spent in pure Python (build + transpile)
    #                 This runs on your CPU regardless of backend.
    #                 It is NOT the bottleneck on IBM hardware.
    #   t_quantum   = time spent waiting on the backend (submit + result)
    #                 On simulator this is fast. On IBM hardware THIS is
    #                 the number that must stay under ~1 minute.
    #                 It includes network round-trip + queue wait + gate execution.
    timing = {}

    # ── CLASSICAL PHASE: circuit construction ────────────────────────────────
    # Pure Python — no backend involved. Runs identically on laptop or IBM.
    t0 = time.time()
    circuit, n_iter = build_grover_circuit(target_value)
    timing['build'] = time.time() - t0
    print(f"\n  [CLASSICAL] Build circuit:       {timing['build']:.4f}s")
    print(f"  [Circuit]   Raw depth:           {circuit.depth()} layers")
    print(f"  [Circuit]   Raw gate count:      {circuit.size()} gates")

    # ── CLASSICAL PHASE: transpilation ───────────────────────────────────────
    # Still runs locally on your CPU, but the output is backend-specific.
    # On IBM hardware, optimization_level=2 also routes qubits to the chip's
    # physical connectivity graph, which can add SWAP gates and increase depth.
    # Transpile time on IBM tends to be longer (~2-5s) vs simulator (~0.5s).
    t1 = time.time()
    transpiled = transpile(circuit, backend, optimization_level=2)
    timing['transpile'] = time.time() - t1
    print(f"  [CLASSICAL] Transpile:           {timing['transpile']:.4f}s")
    print(f"  [Circuit]   Transpiled depth:    {transpiled.depth()} layers")
    print(f"  [Circuit]   Transpiled gates:    {transpiled.size()} gates")

    # ── CLASSICAL subtotal ────────────────────────────────────────────────────
    timing['classical_total'] = timing['build'] + timing['transpile']
    print(f"  [CLASSICAL] ── subtotal:         {timing['classical_total']:.4f}s")  # CHANGED v2.2

    # ── QUANTUM PHASE: job submission ─────────────────────────────────────────
    # From here on, time is dominated by the backend.
    # On simulator: near-instant. On IBM: network + job queue entry.
    t2 = time.time()
    job = backend.run(transpiled, shots=SHOTS)
    timing['submit'] = time.time() - t2
    print(f"\n  [QUANTUM]   Job submit:          {timing['submit']:.4f}s")  # CHANGED v2.2

    # ── QUANTUM PHASE: waiting for result ─────────────────────────────────────
    # On simulator: ~0.5s. On IBM hardware: can be 30-300s depending on queue.
    # THIS is the value your mentor cares about keeping under ~1 minute.
    t3 = time.time()
    result = job.result()
    counts = result.get_counts()
    timing['result'] = time.time() - t3
    print(f"  [QUANTUM]   Result retrieval:    {timing['result']:.4f}s")  # CHANGED v2.2

    # ── QUANTUM subtotal ──────────────────────────────────────────────────────
    timing['quantum_total'] = timing['submit'] + timing['result']
    print(f"  [QUANTUM]   ── subtotal:         {timing['quantum_total']:.4f}s")   # CHANGED v2.2
    print(f"              (this is what IBM hardware must keep under ~60s)")        # CHANGED v2.2

    timing['total'] = timing['classical_total'] + timing['quantum_total']
    print(f"\n  [TOTAL]     Classical + Quantum: {timing['total']:.4f}s")          # CHANGED v2.2

    # Parse counts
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
        'mode':          MODE,
        'backend':       backend_name,
        'target':        target_value,
        'found':         most_common,
        'target_prob':   target_prob,
        'success':       success,
        'distribution':  values,
        'timing':        timing,
        'circuit_depth': transpiled.depth(),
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
    print("  ISM Research Project -- v2.2")
    print("="*60)

    t_start = time.time()

    # Step 1: Resolve backend -- this is the only place MODE is consulted
    print("\n" + "="*60)
    print("BACKEND INITIALIZATION")
    print("="*60)
    backend, backend_name = get_backend()

    # Step 2: Classical SHA-1 demonstration
    hasher = SHA1_21Bit()
    delta1, delta2, state1, state2 = run_classical_demo(hasher)

    if delta1 is None:
        print("\nNo collision found -- cannot continue to quantum section.")
        return

    # Step 3: Quantum search -- passes backend in, never touches MODE again
    target_byte = delta1[0]
    print(f"\n  Quantum target: byte {target_byte} (0x{target_byte:02X})")
    result = run_ideal(target_byte, backend, backend_name)

    # Step 4: Summary
    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)
    print(f"  Backend:              {backend_name}")
    print(f"  Collision found:      delta1=0x{delta1.hex().upper()}, delta2=0x{delta2.hex().upper()}")
    print(f"  Grover result:        {'SUCCESS' if result['success'] else 'target visible in distribution'}")
    print(f"  Target probability:   {result['target_prob']:.1%}")

    # CHANGED v2.2: summary now mirrors the classical/quantum split from run_ideal()
    # so you can immediately see which bucket to optimize when moving to IBM hardware.
    print(f"\n  Timing (CLASSICAL — runs on your CPU, not IBM's QPU):")
    print(f"    Build circuit:      {result['timing']['build']:.4f}s")
    print(f"    Transpile:          {result['timing']['transpile']:.4f}s")
    print(f"    Classical subtotal: {result['timing']['classical_total']:.4f}s")
    print(f"\n  Timing (QUANTUM — this is what must stay under ~60s on IBM hardware):")
    print(f"    Job submit:         {result['timing']['submit']:.4f}s")
    print(f"    Result retrieval:   {result['timing']['result']:.4f}s")
    print(f"    Quantum subtotal:   {result['timing']['quantum_total']:.4f}s")
    print(f"\n  TOTAL (classical + quantum): {result['timing']['total']:.4f}s")
    print(f"\n  Circuit depth:        {result['circuit_depth']} layers")
    print(f"  Grover iterations:    {result['n_iterations']}")
    print(f"  Total runtime:        {time.time() - t_start:.3f}s")

    print("\n" + "="*60)
    print("  READY FOR STEPS 4-6: Noise models plug in here.")
    print("  run_noisy_simple(target, backend, backend_name)")
    print("  run_noisy_backend(target, backend, backend_name)")
    print("  Same backend object -- no config changes needed.")
    print("="*60)


if __name__ == "__main__":
    main()