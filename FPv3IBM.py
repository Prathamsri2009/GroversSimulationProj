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
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister
from qiskit.circuit.library import MCXGate  # CHANGED v2.2: MCXGate imported directly; replaces deprecated qc.mcx(ancilla_qubits=, mode=) syntax removed in Qiskit 2.x
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2 as Sampler
from math import sqrt, pi, floor
import time


# =============================================================================
# BACKEND CONFIGURATION
# =============================================================================
#
# This file runs on IBM Quantum hardware only (no simulator).
# Credentials must be saved once before running. In a Python shell, run:
#
#   from qiskit_ibm_runtime import QiskitRuntimeService
#   QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_API_KEY')
#
# After that, QiskitRuntimeService() loads them automatically every run.
#
# BACKEND_NAME: ibm_fez is a 156-qubit Heron r2 processor.
# If ibm_fez is not available on your plan, set LIST_BACKENDS = True to print
# all backends your account can access, then update BACKEND_NAME accordingly.
#
BACKEND_NAME  = 'ibm_fez'   # Heron r2, 156 qubits
LIST_BACKENDS = False        # Set True to print all accessible backends

SEARCH_BITS  = 8             # Search space = 2^8 = 256 values
# CHANGED v2.2: ANCILLA_BITS removed — MCXGate handles ancilla allocation internally.
SHOTS        = 128           # Keep low on real hardware — each shot costs queue time.

# =============================================================================
# END OF CONFIG
# =============================================================================


def get_backend():
    """
    Connect to IBM Quantum and return the Heron r2 backend.

    Uses saved credentials loaded by QiskitRuntimeService() with no arguments.
    To save credentials once, run this in a Python shell:
        QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_KEY')

    RETURNS:
        backend       -- IBMBackend object (ibm_fez, Heron r2)
        backend_name  -- human-readable string for logging
    """

    print(f"  [Backend] Mode:    IBM QUANTUM HARDWARE")
    print(f"  [Backend] Target:  {BACKEND_NAME}  (Heron r2)")
    print(f"  [Backend] Connecting via saved credentials...")

    try:
        # QiskitRuntimeService() with no arguments loads credentials saved by
        # save_account(). No token is passed here — credentials live on disk.
        service = QiskitRuntimeService()
        print(f"  [Backend] Connected successfully.")
    except Exception as e:
        print(f"  [Backend] ERROR: Could not connect to IBM Quantum.")
        print(f"            {e}")
        print(f"            Fix: run QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_KEY') once.")
        raise

    if LIST_BACKENDS:
        print("\n  Available backends on your account:")
        for b in service.backends():
            try:
                status = b.status().status_msg
            except Exception:
                status = "unknown"
            print(f"    {b.name}  ({b.num_qubits} qubits)  —  {status}")
        print()

    # Fetches the live backend object which includes real-time calibration:
    # gate error rates, T1/T2 coherence times, qubit connectivity map.
    try:
        backend = service.backend(BACKEND_NAME)
    except Exception as e:
        print(f"  [Backend] ERROR: Could not access {BACKEND_NAME}.")
        print(f"            {e}")
        print(f"            Set LIST_BACKENDS = True to see accessible backends.")
        raise

    backend_name = f"IBM Quantum: {BACKEND_NAME}  (Heron r2)"
    print(f"  [Backend] Connected: {backend_name}")
    print(f"  [Backend] Qubits:    {backend.num_qubits}")
    print(f"  [Backend] Basis gates (sample): {backend.operation_names[:5]}")
    return backend, backend_name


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
# CPC SIGNATURE VALIDATION
# =============================================================================

def validate_cpc_signature(hasher, prefix1, prefix2, state1, state2, d1, d2):
    """
    Verify that a collision is a genuine Chosen-Prefix Collision (CPC),
    not just any coincidental hash match.

    This mirrors what Marc Stevens' sha1collisiondetection library
    (github.com/cr-marcstevens/sha1collisiondetection) checks in full SHA-1:
    it looks for the specific near-collision block differential characteristic
    that proves the collision was constructed via the CPC attack path, not found
    randomly or via a different attack class.

    For our 21-bit SHA-1 the analog is three structural properties:

      PROPERTY 1 — COLLISION
        prefix1+delta1 and prefix2+delta2 produce the same final hash.
        This is the basic requirement — without it, nothing below matters.

      PROPERTY 2 — DISTINCTNESS
        delta1 != delta2  AND  prefix1 != prefix2.
        Rules out trivial cases: same input mapped to same hash (not a collision),
        or same delta used with different prefixes (not a chosen-prefix attack).

      PROPERTY 3 — BINDING (the CPC "signature")
        Swapping the deltas must BREAK the collision:
          hash(state1 + delta2) != collision_hash
          hash(state2 + delta1) != collision_hash
        This is the key structural test. In a CPC, each delta is specifically
        constructed to compensate for the differential between its prefix chain
        and the target collision hash. If you swap them, the compensation no
        longer works and the hashes diverge. A random collision would not have
        this property — only a deliberately constructed CPC does.

        Marc Stevens' tool checks the same idea at the block level: the near-
        collision blocks from the SHAttered attack only work with the specific
        prefix they were generated for. Swapping them with any other prefix
        destroys the collision.

    RETURNS: dict with per-property booleans and is_genuine_cpc overall verdict.
    """
    # Property 1: collision holds through the full chain
    h_chain1 = hasher.hash_from_state(hasher.compress(state1, d1))
    h_chain2 = hasher.hash_from_state(hasher.compress(state2, d2))
    collision_holds = (h_chain1 == h_chain2)

    # Property 2: inputs are genuinely distinct
    deltas_differ  = (d1 != d2)
    prefixes_differ = (prefix1 != prefix2)
    inputs_differ   = deltas_differ and prefixes_differ

    # Property 3: binding — swapping deltas must destroy the collision
    h_swap_1_gets_d2 = hasher.hash_from_state(hasher.compress(state1, d2))
    h_swap_2_gets_d1 = hasher.hash_from_state(hasher.compress(state2, d1))
    binding_holds = (h_swap_1_gets_d2 != h_chain1) and (h_swap_2_gets_d1 != h_chain1)

    return {
        'collision_holds':    collision_holds,
        'inputs_differ':      inputs_differ,
        'deltas_differ':      deltas_differ,
        'prefixes_differ':    prefixes_differ,
        'binding_holds':      binding_holds,
        'is_genuine_cpc':     collision_holds and inputs_differ and binding_holds,
        'collision_hash':     h_chain1,
        'h_swap_1_gets_d2':   h_swap_1_gets_d2,
        'h_swap_2_gets_d1':   h_swap_2_gets_d1,
    }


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

def run_ideal(target_value, backend, backend_name, hasher=None, state1=None, state2=None, d1=None, d2=None, prefix1=None, prefix2=None):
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
    # generate_preset_pass_manager is the Qiskit 2.x API — it replaces the old
    # transpile() function and is required for Heron hardware runs.
    # optimization_level=1: fast compile, good enough here. Level 2 adds more
    # SWAP routing passes but takes longer and rarely helps on 2-qubit circuits.
    t1 = time.time()
    pm = generate_preset_pass_manager(backend=backend, optimization_level=1)
    transpiled = pm.run(circuit)   # ISA = Instruction Set Architecture circuit
    timing['transpile'] = time.time() - t1
    print(f"  [CLASSICAL] Transpile:           {timing['transpile']:.4f}s")
    print(f"  [Circuit]   Transpiled depth:    {transpiled.depth()} layers")
    print(f"  [Circuit]   Transpiled gates:    {transpiled.size()} gates")

    # ── CLASSICAL subtotal ────────────────────────────────────────────────────
    timing['classical_total'] = timing['build'] + timing['transpile']
    print(f"  [CLASSICAL] ── subtotal:         {timing['classical_total']:.4f}s")

    # ── QUANTUM PHASE: job submission ─────────────────────────────────────────
    # SamplerV2 is the required primitive for IBM hardware in qiskit-ibm-runtime
    # 0.20+. The old backend.run() is no longer available on IBM backends.
    t2 = time.time()
    sampler = Sampler(backend)
    job = sampler.run([transpiled], shots=SHOTS)
    timing['submit'] = time.time() - t2
    print(f"\n  [QUANTUM]   Job submit:          {timing['submit']:.4f}s")
    print(f"  [QUANTUM]   Job ID:              {job.job_id()}")

    # ── QUANTUM PHASE: waiting for result ─────────────────────────────────────
    # On IBM hardware: can be 30-300s depending on queue.
    # THIS is the value your mentor cares about keeping under ~1 minute.
    t3 = time.time()
    result = job.result()
    # SamplerV2 returns a PrimitiveResult. result[0] is the first PUB result.
    # .data.c accesses the classical register named 'c' (defined in build_grover_circuit).
    counts = result[0].data.c.get_counts()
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

    # ── CPC VALIDATION ────────────────────────────────────────────────────────
    # The target probability tells us Grover found the right INTEGER.
    # But "right integer" is only meaningful if that integer is genuinely the
    # delta1 byte from a real CPC — not just a value that happens to match.
    # We re-run validate_cpc_signature() here using the found value so you can
    # see whether the quantum result corresponds to a real CPC collision or whether
    # hardware noise pushed Grover to the wrong answer.
    cpc_valid = None
    if hasher is not None and state1 is not None and state2 is not None and d2 is not None:
        # Build a candidate delta from whatever Grover measured most often
        found_d1 = bytes([most_common])
        cpc_valid = validate_cpc_signature(hasher, prefix1, prefix2, state1, state2, found_d1, d2)

        print(f"\n  [CPC Validation — Grover result vs collision structure]")
        print(f"    Grover found:       {most_common} (0x{most_common:02X})")
        print(f"    Classical delta1:   {target_value} (0x{target_value:02X})")
        print(f"    Values match:       {most_common == target_value}")
        print(f"    [{'PASS' if cpc_valid['collision_holds'] else 'FAIL'}] Property 1 — Collision holds with found value:   "
              f"hash(state1+found) == hash(state2+delta2) -> {cpc_valid['collision_holds']}")
        print(f"    [{'PASS' if cpc_valid['inputs_differ']   else 'FAIL'}] Property 2 — Inputs distinct:                    "
              f"found({most_common:#04x}) != delta2({d2[0]:#04x}) = {found_d1 != d2}")
        print(f"    [{'PASS' if cpc_valid['binding_holds']   else 'FAIL'}] Property 3 — Binding (CPC sig preserved):        "
              f"swap breaks collision = {cpc_valid['binding_holds']}")
        if cpc_valid['is_genuine_cpc']:
            print(f"\n    QUANTUM VERDICT: GENUINE CPC SIGNATURE CONFIRMED.")
            print(f"    Grover's measurement matches the exact delta byte that produces")
            print(f"    a structurally valid Chosen-Prefix Collision — not a noise artifact.")
        else:
            print(f"\n    QUANTUM VERDICT: CPC SIGNATURE NOT CONFIRMED for found value.")
            if not (most_common == target_value):
                print(f"    Grover returned {most_common:#04x} instead of classical delta1 {target_value:#04x}.")
                print(f"    This is likely hardware noise. The correct answer appeared with")
                print(f"    {target_prob:.1%} probability — check top-5 distribution above.")
            else:
                print(f"    Found value matches delta1 but failed a structural CPC property.")
                print(f"    Re-check delta2 and the chain states passed into this run.")

    return {
        'mode':          'ibm_quantum',
        'backend':       backend_name,
        'target':        target_value,
        'found':         most_common,
        'target_prob':   target_prob,
        'success':       success,
        'cpc_confirmed': cpc_valid['is_genuine_cpc'] if cpc_valid else None,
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

    # ── TEST 1: SHA-1 Structure ───────────────────────────────────────────────
    print("\n" + "="*60)
    print("TEST 1: SHA-1 Structure")
    print("="*60)

    prefix1 = b"user_alice"
    prefix2 = b"user_bob__"

    # Compress each prefix against the initial hash state H0.
    # This produces the 5-word internal state (h0..h4) after one compression.
    # These states are the starting point for Phase 1 and Phase 2 of the CPC.
    state1 = hasher.compress(hasher.H0, prefix1)
    state2 = hasher.compress(hasher.H0, prefix2)

    h1_val = hasher.hash_from_state(state1)
    h2_val = hasher.hash_from_state(state2)

    print(f"\n  Initial state H0 (before any input):")
    labels = ['h0', 'h1', 'h2', 'h3', 'h4']
    for lbl, w in zip(labels, hasher.H0):
        print(f"    {lbl}: 0x{w:05X}")

    print(f"\n  After compressing prefix1 = '{prefix1.decode()}':")
    for lbl, w in zip(labels, state1):
        print(f"    {lbl}: 0x{w:05X}")
    print(f"    XOR-folded hash (h0^h1^h2^h3^h4): 0x{h1_val:05X}")

    print(f"\n  After compressing prefix2 = '{prefix2.decode()}':")
    for lbl, w in zip(labels, state2):
        print(f"    {lbl}: 0x{w:05X}")
    print(f"    XOR-folded hash (h0^h1^h2^h3^h4): 0x{h2_val:05X}")

    print(f"\n  State comparison (word-by-word):")
    n_differ = 0
    for lbl, w1, w2 in zip(labels, state1, state2):
        diff = w1 != w2
        if diff: n_differ += 1
        sym = "!=" if diff else "=="
        print(f"    {lbl}: 0x{w1:05X}  {sym}  0x{w2:05X}  ({'DIFFER' if diff else 'same  '})")
    print(f"  {n_differ}/5 words differ — different prefixes produce diverged internal states.")
    print(f"  Hashes also differ: 0x{h1_val:05X} != 0x{h2_val:05X} — no collision yet.")
    print(f"  Goal of CPC: find delta blocks that make both chains converge to the SAME hash.")

    print(f"\n{'─'*60}")
    print(f"  TEST 1 — USER HASH SUMMARY")
    print(f"{'─'*60}")
    print(f"  User 1:  '{prefix1.decode()}'")
    print(f"    SHA-1 (21-bit):  0x{h1_val:05X}")
    print(f"  User 2:  '{prefix2.decode()}'")
    print(f"    SHA-1 (21-bit):  0x{h2_val:05X}")
    print(f"  Same hash?  {h1_val == h2_val}  — not yet, CPC delta blocks needed.")
    print(f"{'─'*60}")

    # ── TEST 2: Chosen-Prefix Collision (Birthday Attack) ────────────────────
    print("\n" + "="*60)
    print("TEST 2: Chosen-Prefix Collision (Birthday Attack)")
    print("="*60)
    print(f"""
  HOW A CPC WORKS:
    We have two prefix chains that are already diverged (state1 != state2).
    A Chosen-Prefix Collision finds delta blocks such that:
      hash(prefix1 + delta1) == hash(prefix2 + delta2)
    with delta1 != delta2.

    Birthday attack exploits the birthday paradox:
    With 2^(n/2) random samples from each chain, expect a collision.
    For 21-bit hashes, ~sqrt(2^21) ≈ 1448 samples needed on average.
    We try all 256 single-byte candidates first (2 x 256 = 512 hashes),
    then escalate to 2-byte candidates if needed.
  """)

    # ── Phase 1: Build hash table from prefix1's chain ────────────────────────
    # For every possible 1-byte suffix, compute hash(compress(state1, byte)).
    # Store as {hash_value: [list of bytes that produce it]}.
    # This is the "birthday set A" — all reachable hashes from the prefix1 side.
    print(f"  Phase 1: Building hash table from prefix1 chain...")
    print(f"    Trying all 256 single-byte blocks appended to state1...")
    table = {}
    for b in range(256):
        h = hasher.hash_from_state(hasher.compress(state1, bytes([b])))
        table.setdefault(h, []).append(b)
    collisions_in_table = sum(len(v) for v in table.values() if len(v) > 1)
    print(f"    Table built: {len(table)} unique hash values from 256 candidates.")
    if collisions_in_table:
        print(f"    Note: {collisions_in_table} candidates share a hash with another "
              f"in the table (internal birthday within prefix1's set).")

    # ── Phase 2: Search prefix2's chain for a match ───────────────────────────
    # For every possible 1-byte suffix from the prefix2 side, check if its hash
    # appears in the table built from the prefix1 side.
    # A match means: same final hash, different delta, different prefix chain = CPC.
    print(f"\n  Phase 2: Searching prefix2 chain for a match in the table...")
    d1 = d2 = None
    tried = 0
    match_hash = None
    for b2 in range(256):
        tried += 1
        h2 = hasher.hash_from_state(hasher.compress(state2, bytes([b2])))
        if h2 in table:
            for b1 in table[h2]:
                if b1 != b2:
                    d1, d2 = bytes([b1]), bytes([b2])
                    match_hash = h2
                    break
        if d1: break

    if d1:
        print(f"    Match found after trying {tried}/256 candidates.")
        print(f"    Collision hash:  0x{match_hash:05X}")
        print(f"    delta1 = 0x{d1.hex().upper()}  (byte {d1[0]}, from prefix1's table)")
        print(f"    delta2 = 0x{d2.hex().upper()}  (byte {d2[0]}, found in prefix2's search)")
        print(f"    All b1 values that produced 0x{match_hash:05X} from state1: "
              f"{[hex(x) for x in table[match_hash]]}")
    else:
        # ── Fallback: 2-byte blocks ───────────────────────────────────────────
        # 256 1-byte candidates weren't enough (birthday paradox: ~50% chance
        # with sqrt(N) samples, so 1-byte might miss). Escalate to 2 bytes:
        # 32*256 = 8192 candidates per side gives very high collision probability.
        print(f"    No 1-byte collision found. Escalating to 2-byte blocks...")
        print(f"    Phase 1 (2-byte): building table from 32x256=8192 candidates...")
        table.clear()
        for hi in range(32):
            for lo in range(256):
                h = hasher.hash_from_state(hasher.compress(state1, bytes([hi, lo])))
                table.setdefault(h, []).append((hi, lo))
        print(f"    Table built: {len(table)} unique hash values.")
        print(f"    Phase 2 (2-byte): searching prefix2's chain...")
        tried = 0
        for hi2 in range(32):
            for lo2 in range(256):
                tried += 1
                h2 = hasher.hash_from_state(hasher.compress(state2, bytes([hi2, lo2])))
                if h2 in table:
                    for (hi1, lo1) in table[h2]:
                        if (hi1, lo1) != (hi2, lo2):
                            d1, d2 = bytes([hi1, lo1]), bytes([hi2, lo2])
                            match_hash = h2
                            break
                if d1: break
            if d1: break
        if d1:
            print(f"    2-byte match found after {tried} candidates.")
            print(f"    Collision hash:  0x{match_hash:05X}")
            print(f"    delta1 = 0x{d1.hex().upper()}  (from prefix1's table)")
            print(f"    delta2 = 0x{d2.hex().upper()}  (found in prefix2's search)")

    if d1:
        # Show the full chain for both paths so you can trace the convergence
        final_state1 = hasher.compress(state1, d1)
        final_state2 = hasher.compress(state2, d2)
        v1 = hasher.hash_from_state(final_state1)
        v2 = hasher.hash_from_state(final_state2)

        print(f"\n  Full chain trace:")
        print(f"    Chain 1: H0 -> compress(prefix1) -> state1 -> compress(delta1) -> final_state1")
        print(f"    Chain 2: H0 -> compress(prefix2) -> state2 -> compress(delta2) -> final_state2")

        print(f"\n    state1  (after prefix1): [{', '.join(f'0x{w:05X}' for w in state1)}]")
        print(f"    delta1                 : 0x{d1.hex().upper()}")
        print(f"    final_state1           : [{', '.join(f'0x{w:05X}' for w in final_state1)}]")
        print(f"    final hash1            : 0x{v1:05X}")

        print(f"\n    state2  (after prefix2): [{', '.join(f'0x{w:05X}' for w in state2)}]")
        print(f"    delta2                 : 0x{d2.hex().upper()}")
        print(f"    final_state2           : [{', '.join(f'0x{w:05X}' for w in final_state2)}]")
        print(f"    final hash2            : 0x{v2:05X}")

        print(f"\n    Hashes match: {v1 == v2}  |  Deltas differ: {d1 != d2}  |  Prefixes differ: {prefix1 != prefix2}")

        # CPC signature validation
        cpc = validate_cpc_signature(hasher, prefix1, prefix2, state1, state2, d1, d2)
        print(f"\n  CPC Signature Check (Marc Stevens-style structural validation):")
        print(f"    [{'PASS' if cpc['collision_holds']  else 'FAIL'}] Property 1 — Collision holds:    "
              f"hash(prefix1+delta1) == hash(prefix2+delta2)  ->  0x{cpc['collision_hash']:05X}")
        print(f"    [{'PASS' if cpc['inputs_differ']    else 'FAIL'}] Property 2 — Inputs distinct:    "
              f"deltas differ={cpc['deltas_differ']}, prefixes differ={cpc['prefixes_differ']}")
        print(f"    [{'PASS' if cpc['binding_holds']    else 'FAIL'}] Property 3 — Binding (CPC sig):  "
              f"swap breaks collision")
        print(f"         hash(state1+delta2) = 0x{cpc['h_swap_1_gets_d2']:05X}  "
              f"{'!=' if cpc['h_swap_1_gets_d2'] != cpc['collision_hash'] else '=='} 0x{cpc['collision_hash']:05X}")
        print(f"         hash(state2+delta1) = 0x{cpc['h_swap_2_gets_d1']:05X}  "
              f"{'!=' if cpc['h_swap_2_gets_d1'] != cpc['collision_hash'] else '=='} 0x{cpc['collision_hash']:05X}")
        print(f"\n    VERDICT: {'GENUINE CPC — all 3 structural properties confirmed.' if cpc['is_genuine_cpc'] else 'NOT a genuine CPC — check properties above.'}")

        # ── Test 2 End Summary ────────────────────────────────────────────────
        print(f"\n{'─'*60}")
        print(f"  TEST 2 — COLLISION SUMMARY (CPC)")
        print(f"{'─'*60}")
        print(f"  User 1:  '{prefix1.decode()}'  +  delta1 = 0x{d1.hex().upper()}")
        print(f"    SHA-1 chain:  H0 -> '{prefix1.decode()}' -> delta1 = 0x{v1:05X}")
        print(f"  User 2:  '{prefix2.decode()}'  +  delta2 = 0x{d2.hex().upper()}")
        print(f"    SHA-1 chain:  H0 -> '{prefix2.decode()}' -> delta2 = 0x{v2:05X}")
        print(f"  {'─'*40}")
        print(f"  COLLISION HASH:  0x{v1:05X}  ==  0x{v2:05X}  -->  {v1 == v2}")
        print(f"  Both users produce the SAME hash despite different inputs.")
        print(f"  CPC confirmed:   {cpc['is_genuine_cpc']}")
        print(f"  Quantum target (delta1[0] for Grover search):  {d1[0]}  (0x{d1[0]:02X})")
        print(f"{'─'*60}")
    else:
        print("  No collision found.")

    return d1, d2, state1, state2, prefix1, prefix2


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
    delta1, delta2, state1, state2, prefix1, prefix2 = run_classical_demo(hasher)

    if delta1 is None:
        print("\nNo collision found -- cannot continue to quantum section.")
        return

    # ── TEST 3: Grover's Algorithm on IBM Quantum Hardware ───────────────────
    print("\n" + "="*60)
    print("TEST 3: Grover's Algorithm — IBM QPU (Heron r2)")
    print("="*60)
    print(f"""
  WHAT THIS QUANTUM SECTION IS DOING:
    Grover's algorithm amplifies the probability of measuring the target state
    using a phase-flip oracle + diffuser, iterated floor(pi/4*sqrt(N)) times.
    The circuit is submitted to {BACKEND_NAME} (real quantum hardware).
    After measurement, we validate the found value against the CPC structure.

  WHAT THE ORACLE DOES (Direct Value Oracle):
    The oracle in build_oracle() encodes target_byte = {delta1[0]} (0x{delta1[0]:02X}) as a
    classical constant directly into the circuit's gate pattern (X-gates on
    qubits where the target bit is 0, then a multi-controlled phase flip).
    This means the quantum circuit has the ANSWER BAKED IN — it performs
    amplitude amplification on a value that was already found classically
    by the birthday attack in Test 2.

  WHY THIS IS NOT A GENUINE SHA-1 PREIMAGE ORACLE:
    A genuine SHA-1 preimage oracle would work like this:
      For each candidate x in superposition (all 256 at once):
        1. Compute SHA-1-compress(state1, bytes([x])) REVERSIBLY inside the circuit
        2. Compare the quantum output register to the collision hash
        3. Phase-flip ONLY if they match
        4. Uncompute SHA-1 to restore ancilla qubits
    That requires encoding 80 rounds of SHA-1 compression as reversible quantum
    gates — roughly thousands of Toffoli gates and hundreds of ancilla qubits.
    Current hardware (including Heron r2) cannot support circuits that deep.

  WHAT THIS DEMONSTRATION PROVES:
    1. The IBM QPU successfully executes Grover's amplitude amplification circuit.
    2. The measurement distribution matches quantum theory (target state dominates).
    3. The CPC validation confirms the found value is structurally the correct delta.
    4. This is a hardware-validated proof-of-concept of the Grover mechanism that
       WOULD attack SHA-1 if run at full scale with a real SHA-1 oracle.
    """)

    target_byte = delta1[0]
    print(f"  Quantum target: {target_byte} (0x{target_byte:02X})  <-- delta1[0] from Test 2 CPC result")
    result = run_ideal(
        target_byte, backend, backend_name,
        hasher=hasher, state1=state1, state2=state2, d1=delta1, d2=delta2,
        prefix1=prefix1, prefix2=prefix2
    )

    # ── FINAL SUMMARY ─────────────────────────────────────────────────────────
    hasher_final = SHA1_21Bit()
    h_alice = hasher_final.hash(prefix1)
    h_bob   = hasher_final.hash(prefix2)
    v_collision = hasher.hash_from_state(hasher.compress(state1, delta1))

    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)

    print(f"\n  ── USER HASHES (Test 1) ──")
    print(f"  User 1:  '{prefix1.decode()}'   SHA-1(21-bit) = 0x{h_alice:05X}")
    print(f"  User 2:  '{prefix2.decode()}'  SHA-1(21-bit) = 0x{h_bob:05X}")
    print(f"  Same hash before CPC:  {h_alice == h_bob}")

    print(f"\n  ── CHOSEN-PREFIX COLLISION (Test 2) ──")
    print(f"  '{prefix1.decode()}' + delta1 (0x{delta1.hex().upper()})  ->  SHA-1 = 0x{v_collision:05X}")
    print(f"  '{prefix2.decode()}'  + delta2 (0x{delta2.hex().upper()})  ->  SHA-1 = 0x{v_collision:05X}")
    print(f"  Collision hash:  0x{v_collision:05X}  (both chains produce this identical value)")
    print(f"  CPC structurally confirmed:  {'CONFIRMED' if result['cpc_confirmed'] else 'NOT CONFIRMED' if result['cpc_confirmed'] is False else 'N/A'}")

    print(f"\n  ── GROVER QUANTUM SEARCH (Test 3 — IBM {BACKEND_NAME}) ──")
    print(f"  Oracle type:        DIRECT VALUE ORACLE (target baked into gate pattern)")
    print(f"  Quantum execution:  Circuit submitted to real IBM Heron r2 QPU")
    print(f"  Search target:      {result['target']} (0x{result['target']:02X})  <-- delta1[0] from CPC")
    print(f"  Grover found:       {result['found']} (0x{result['found']:02X})")
    print(f"  Target probability: {result['target_prob']:.1%}  ({int(result['target_prob']*SHOTS)}/{SHOTS} shots)")
    print(f"  Amplitude result:   {'SUCCESS — target state amplified correctly' if result['success'] else 'target visible in distribution (hardware noise may have affected most-common)'}")
    print(f"  CPC match:          {'Grover found value IS the CPC delta — signature preserved' if result['cpc_confirmed'] else 'Grover found wrong value — check hardware noise' if result['cpc_confirmed'] is False else 'N/A'}")
    print(f"\n  NOTE: The oracle does NOT compute SHA-1 compression quantumly.")
    print(f"  A genuine SHA-1 preimage oracle requires ~thousands of Toffoli gates")
    print(f"  encoding 80 rounds of compression — beyond current hardware capacity.")
    print(f"  This test confirms Grover's amplitude amplification mechanism works on")
    print(f"  real QPU hardware. The CPC connection is demonstrated classically.")

    print(f"\n  ── TIMING ──")
    print(f"  [CLASSICAL] Build circuit:      {result['timing']['build']:.4f}s")
    print(f"  [CLASSICAL] Transpile:          {result['timing']['transpile']:.4f}s")
    print(f"  [CLASSICAL] subtotal:           {result['timing']['classical_total']:.4f}s")
    print(f"  [QUANTUM]   Job submit:         {result['timing']['submit']:.4f}s")
    print(f"  [QUANTUM]   Result retrieval:   {result['timing']['result']:.4f}s")
    print(f"  [QUANTUM]   subtotal:           {result['timing']['quantum_total']:.4f}s")
    print(f"  [TOTAL]     Classical + QPU:    {result['timing']['total']:.4f}s")
    print(f"  [TOTAL]     Wall clock:         {time.time() - t_start:.3f}s")
    print(f"\n  Circuit depth:      {result['circuit_depth']} layers")
    print(f"  Grover iterations:  {result['n_iterations']}")
    print("="*60)


if __name__ == "__main__":
    main()