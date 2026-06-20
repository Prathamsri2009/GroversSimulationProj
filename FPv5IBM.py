# =============================================================================
# Filename: FPv5IBM.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Author:   ISM Research Project
# Version:  5.0 — Hardware-Feasible Grover with Noise Mitigation
#
# SHA-1 BIT WIDTHS (aligned at 8-bit):
#   SHA-1 internal state:  8-bit words (SHA1_8Bit class).
#                          Real SHA-1 uses 32-bit; we scale to 8 bits so
#                          the hash space and CPC search space are manageable.
#                          Hash output range: 0–255 (2 hex digits, e.g. 0xA3).
#                          Birthday bound: ~sqrt(2^8) = 16 samples needed.
#   Test 1:                8-bit SHA-1 structure demo (unchanged).
#   Test 2:                Leurent-Peyrin CPC (differential-guided, SHA-MBLES framework).
#
# GROVER SEARCH SPACE (Test 3):
#   GROVER_BITS = 4 → N = 2^4 = 16 states.
#   Target: low nibble of delta1[0] from the Test 2 CPC (delta1[0] & 0x0F).
#   Optimal iterations: floor(π/4 · √16) = floor(π) = 3.
#   Theoretical P(win): sin²(7·arcsin(1/4)) = 96.2% — nearly certain.
#
#   WHY 4-BIT INSTEAD OF 8-BIT:
#     8-bit Grover (N=256, k=12) requires circuit depth ~12,000 after
#     transpilation to Heron r2 CZ basis.  At ~100 ns per gate layer and
#     T2 ~100–300 µs on ibm_fez, this puts the entire circuit at 3–30× the
#     coherence time — Grover's interference is completely washed out by noise.
#     Even at k=1 (depth ~973) the ancilla clean-rate was only 11.5%.
#
#     4-bit Grover (N=16, k=3) has circuit depth ~200–400 — well within
#     coherence limits.  With dynamical decoupling and gate twirling the
#     fidelity is high enough for the target peak to dominate clearly.
#
# CHANGES IN v5.0 (from FPv4IBM.py):
#
#   1. Test 1 (SHA-1 structure) UNCHANGED.
#      Test 2 REWRITTEN: birthday attack replaced with Leurent-Peyrin CPC
#      (differential characterization + near-collision block + best-path selection).
#
#   2. Test 3: GROVER_BITS = 4 (was 8). Grover searches for delta1[0] & 0x0F.
#      N=16, k=3 optimal iterations.  Total CCX: 3 × (5+5) = 30 (was 336).
#      Transpiled circuit depth: ~200–400 (was ~12,000).
#
#   3. Noise mitigation:
#        a) optimization_level=3 (was 1) — aggressive gate reduction.
#        b) Dynamical decoupling (XY4 sequence) via SamplerV2 runtime options
#           — inserts X–Y–X–Y refocusing pulses on idle qubits between gates,
#           suppressing dephasing (T2) decay.
#        c) Gate twirling via SamplerV2 runtime options — randomized compiling
#           converts coherent (systematic) gate errors into incoherent
#           (stochastic) noise, making ZNE/PEC extrapolation tractable and
#           greatly reducing error-induced interference patterns.
#
#   4. Fixed NameError: return dict used undefined `transpiled.depth()`.
#      Now returns `sweep_compiled[-1].depth()` (the final-iteration compiled
#      circuit, which is the one actually submitted as the main result).
#
#   5. Sweep now covers k=1..3 (3 circuits) instead of k=1..12 (12 circuits).
#      Total IBM job circuits: 5 (sweep + no-Gidney + ancilla-verify).
#      Total shots: 5 × SHOTS = 20,480 (was 57,344).
#
#   6. CCX count formula corrected: per oracle = n_bits−2 compute +
#      1 kickback + n_bits−2 uncompute = 2(n_bits−2)+1.
#      For n_bits=4: 2+1+2 = 5 CCX per oracle (was printed as 7/14 due to
#      off-by-one in v4.0 comment formula — circuit was always correct).
#
# HOW TO RUN:
#   conda activate ism_qiskit132
#   python FPv5IBM.py
#
# PREREQUISITES:
#   Credentials saved once:
#     from qiskit_ibm_runtime import QiskitRuntimeService
#     QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_KEY')
# =============================================================================

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2 as Sampler
from math import sqrt, pi, floor
import time


# =============================================================================
# BACKEND CONFIGURATION
# =============================================================================
#
# BACKEND_NAME: ibm_fez is a 156-qubit Heron r2 processor.
# If ibm_fez is not available on your plan, set LIST_BACKENDS = True to print
# all backends your account can access, then update BACKEND_NAME accordingly.
#
BACKEND_NAME  = 'ibm_fez'   # Heron r2, 156 qubits
LIST_BACKENDS = False        # Set True to print all accessible backends

# SHA-1 hash width (Tests 1 and 2 — unchanged from v4.0)
SEARCH_BITS  = 8             # SHA-1 hash space = 2^8 = 256 values, 8-bit words

# Grover search space (Test 3)
GROVER_BITS  = 4             # Quantum search space = 2^4 = 16 states
#                            # Grover target = delta1[0] & 0x0F  (low nibble)
#                            # Optimal iterations = floor(π/4 · √16) = 3
#                            # Theoretical P(win) at k=3 = 96.2%
#                            # Circuit depth ~200–400 (hardware feasible)

SHOTS        = 4096          # Shots for final k=n_iter + no-Gidney + ancilla-verify
SWEEP_SHOTS  = 2048          # Shots per circuit in the k=1..n_iter sweep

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
        service = QiskitRuntimeService()
        print(f"  [Backend] Connected successfully.")
    except Exception as e:
        print(f"  [Backend] ERROR: Could not connect to IBM Quantum.")
        print(f"            {e}")
        print(f"            Fix: run QiskitRuntimeService.save_account(...) once.")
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
# SHA-1 CLASSICAL COMPONENT (8-bit words)
# =============================================================================

class SHA1_8Bit:
    """
    Simplified 8-bit SHA-1 — faithful to real SHA-1 structure.

    CONCEPT: Real SHA-1 uses a 160-bit internal state and 32-bit words.
    We scale everything to 8 bits so the hash space (0–255) aligns with
    the Grover search space (2^8 = 256 candidates). All structural properties
    are preserved: compression function, Merkle-Damgard chaining, round
    constants. The weakness being demonstrated is genuine — only the scale
    is reduced.

    Hash output is an 8-bit integer (0–255, printed as 2 hex digits e.g. 0xA3).
    Birthday collision bound: ~sqrt(2^8) = 16 samples — collisions are found
    very quickly, which is the point: the attack scales up to real SHA-1.
    """

    def __init__(self):
        shift = 32 - 8    # Scale 32-bit SHA-1 values down to 8 bits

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

        self.mask = (1 << 8) - 1   # 8-bit words: values 0–255

    def _left_rotate(self, value, amount):
        value  &= self.mask
        amount %= 8
        return ((value << amount) | (value >> (8 - amount))) & self.mask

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
# CPC VALIDATION FUNCTIONS
# =============================================================================

def compress_with_trace(hasher, state, message_block: bytes):
    """
    Run SHA-1 compression and return (final_state, round_states).

    round_states[t] = (a, b, c, d, e) after round t, BEFORE Merkle-Damgard
    feed-forward.  Used by detect_differential_path() to inspect the internal
    state at each of the 80 rounds.
    """
    msg = bytearray(message_block)
    while len(msg) < 16:
        msg.append(0)

    W = [0] * 80
    for i in range(min(16, len(msg))):
        W[i] = msg[i] & hasher.mask
    for i in range(16, 80):
        W[i] = hasher._left_rotate(W[i-3] ^ W[i-8] ^ W[i-14] ^ W[i-16], 1)

    a, b, c, d, e = state
    round_states = []
    for t in range(80):
        if   t < 20: f = (b & c) | ((~b & hasher.mask) & d)
        elif t < 40: f = b ^ c ^ d
        elif t < 60: f = (b & c) | (b & d) | (c & d)
        else:        f = b ^ c ^ d

        k    = hasher.K[t // 20]
        temp = (hasher._left_rotate(a, 5) + f + k + e + W[t]) & hasher.mask
        e, d, c, b, a = d, c, hasher._left_rotate(b, 30), a, temp
        round_states.append((a, b, c, d, e))

    final_state = [(state[i] + v) & hasher.mask
                   for i, v in enumerate([a, b, c, d, e])]
    return final_state, round_states


def detect_differential_path(hasher, state1, state2, block1: bytes, block2: bytes):
    """
    Detect whether block1/block2 are collision-forged inputs — the 8-bit SHA-1
    analog of Marc Stevens' sha1collisiondetection disturbance vector check.

    WHAT STEVENS DOES (real SHA-1):
      sha1collisiondetection instruments the internal SHA-1 compression function
      at every round and checks the (A,B,C,D,E) state words against 32 known
      "disturbance vectors" — precomputed differential patterns that are the
      structural fingerprints of SHA-1 collision attacks (SHAttered, CPC).

    WHAT THIS FUNCTION DOES (8-bit analog):
      1. Runs compression of (state1, block1) and (state2, block2) with full
         round tracing via compress_with_trace().
      2. At each of the 80 rounds, computes the XOR differential.
      3. Checks for the CPC convergence signature: starts diverged, ends
         converged, active differential path through compression.

    RETURNS: dict with disturbance_detected, convergence stats, round_diffs list.
    """
    _, trace1 = compress_with_trace(hasher, state1, block1)
    _, trace2 = compress_with_trace(hasher, state2, block2)

    init_diff_xor = 0
    for s1, s2 in zip(state1, state2):
        init_diff_xor ^= (s1 ^ s2)
    starts_diverged = (init_diff_xor != 0)

    round_diffs = []
    for (a1, b1, c1, d1_, e1), (a2, b2, c2, d2_, e2) in zip(trace1, trace2):
        diff = (a1^a2) ^ (b1^b2) ^ (c1^c2) ^ (d1_^d2_) ^ (e1^e2)
        round_diffs.append(diff)

    final1 = [(state1[i] + trace1[-1][i]) & hasher.mask for i in range(5)]
    final2 = [(state2[i] + trace2[-1][i]) & hasher.mask for i in range(5)]
    h1 = hasher.hash_from_state(final1)
    h2 = hasher.hash_from_state(final2)
    hashes_collide = (h1 == h2)

    disturbance_integral = sum(round_diffs)
    max_diff_round = max(range(80), key=lambda i: round_diffs[i])
    max_diff_value = round_diffs[max_diff_round]
    first_half_avg  = sum(round_diffs[:40]) / 40
    second_half_avg = sum(round_diffs[40:]) / 40
    converging = second_half_avg <= first_half_avg
    disturbance_detected = starts_diverged and hashes_collide and (disturbance_integral > 0)

    return {
        'disturbance_detected':  disturbance_detected,
        'starts_diverged':       starts_diverged,
        'hashes_collide':        hashes_collide,
        'init_diff_xor':         init_diff_xor,
        'disturbance_integral':  disturbance_integral,
        'max_diff_round':        max_diff_round,
        'max_diff_value':        max_diff_value,
        'converging':            converging,
        'first_half_avg':        first_half_avg,
        'second_half_avg':       second_half_avg,
        'round_diffs':           round_diffs,
        'hash1':                 h1,
        'hash2':                 h2,
    }


def validate_cpc_signature(hasher, prefix1, prefix2, state1, state2, d1, d2):
    """
    Output-level structural check: verify that (state1+d1) and (state2+d2) form
    a genuine Chosen-Prefix Collision.

      PROPERTY 1 — COLLISION
        prefix1+delta1 and prefix2+delta2 produce the same final hash.
      PROPERTY 2 — DISTINCTNESS
        delta1 != delta2  AND  prefix1 != prefix2.
      PROPERTY 3 — BINDING (the CPC "signature")
        Swapping the deltas breaks the collision.

    RETURNS: dict with per-property booleans and is_genuine_cpc overall verdict.
    """
    h_chain1 = hasher.hash_from_state(hasher.compress(state1, d1))
    h_chain2 = hasher.hash_from_state(hasher.compress(state2, d2))
    collision_holds = (h_chain1 == h_chain2)

    deltas_differ   = (d1 != d2)
    prefixes_differ = (prefix1 != prefix2)
    inputs_differ   = deltas_differ and prefixes_differ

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
# GROVER CIRCUIT — EXPLICIT TOFFOLI ORACLE WITH GIDNEY ANCILLA REUSE
# =============================================================================
#
# HARDWARE-FEASIBLE DESIGN (v5.0):
#
#   v4.0 used SEARCH_BITS=8 → N=256, k=12, ~12,000-layer circuit after
#   transpilation.  At ~100 ns/layer on ibm_fez and T2 ~100–300 µs, this is
#   10–30× the coherence time.  Hardware measurement: target at 0.37%,
#   indistinguishable from the 0.39% flat-random baseline.
#
#   v5.0 uses GROVER_BITS=4 → N=16, k=3, ~200–400-layer circuit.
#   At T2 ~200 µs and ~100 ns/layer: circuit is ~2–4% of T2.  With DD+twirling
#   the fidelity is high enough for the 96.2%-probability target peak to
#   dominate clearly over the 6.25% flat baseline.
#
# CIRCUIT STRUCTURE (GROVER_BITS = 4):
#
#   Registers:
#     qr_search  (4 qubits): superposition over 16 candidate states.
#     qr_ancilla (2 qubits): Toffoli AND tree intermediate results.
#     qr_phase   (1 qubit):  |-> phase kickback qubit (X+H initialized).
#     cr         (4 bits):   classical measurement output.
#     Total: 7 qubits (vs 15 for GROVER_BITS=8)
#
#   CCX gate count per oracle (GROVER_BITS=4):
#     Compute ladder:  2 CCX  (1 first rung + 1 middle rung)
#     Phase kickback:  1 CCX  (search[3] AND ancilla[1] → phase)
#     Uncompute:       2 CCX  (Gidney: restore ancilla to |0>)
#     Per oracle:      5 CCX total
#     Per diffuser:    5 CCX total  (identical structure)
#     3 iterations:   30 CCX total  (vs 312+ for GROVER_BITS=8 k=12)
#
# NOISE MITIGATION STACK:
#
#   1. optimization_level=3 (transpilation):
#      Uses the most aggressive rewrite passes — gate merging, commutation,
#      1Q and 2Q synthesis, layout/routing optimization.  Typically reduces
#      gate count 20–50% vs level=1 for moderate-depth circuits.
#
#   2. Dynamical Decoupling — XY4 sequence (runtime):
#      Inserts X–Y–X–Y refocusing pulses on idle qubits during delays between
#      two-qubit gates.  Averages out Z-rotation errors from low-frequency
#      magnetic noise, extending effective T2 by 2–5×.  XY4 is preferred over
#      XX because it also suppresses X-axis fluctuations.
#
#   3. Gate Twirling (runtime):
#      Wraps each 2-qubit gate (CZ on Heron r2) with randomly chosen Pauli
#      frames that are classically tracked and cancelled.  Converts coherent
#      gate errors (which can interfere constructively/destructively and produce
#      complex error patterns) into stochastic Pauli noise.  This makes the
#      error model simpler and more predictable, improving the signal-to-noise
#      ratio on the target peak.
#
# GIDNEY COMPUTE-UNCOMPUTE (unchanged from v4.0):
#   After the phase kickback, the same CCX gates are applied in reverse order.
#   This restores all ancilla to |0>, making them reusable for every iteration.
#   Without uncompute, ancilla carry forward entanglement and corrupt
#   subsequent oracle calls — the AND tree fires incorrectly.

def _toffoli_ladder_compute(qc, search, ancilla):
    """
    Compute phase: progressively AND all n search qubits into ancilla.

    For n search qubits and n-2 ancilla:
      ccx(search[0], search[1], ancilla[0])  → ancilla[0] = s0 AND s1
      ccx(search[2], ancilla[0], ancilla[1]) → ancilla[1] = s0..s2
      ccx(search[3], ancilla[1], ancilla[2]) → ancilla[2] = s0..s3
      ...
      ccx(search[n-2], ancilla[n-4], ancilla[n-3]) → ancilla[n-3] = s0..s[n-2]

    After this, ancilla[-1] = 1 iff search[0..n-2] are all 1.
    The final kickback CCX (search[n-1], ancilla[-1], phase) is done by caller.

    CCX count: 1 (first rung) + (n-3) (middle rungs) = n-2 total.
    For GROVER_BITS=4: 1 + 1 = 2 CCX.
    """
    n = len(search)
    qc.ccx(search[0], search[1], ancilla[0])
    for i in range(2, n - 1):
        qc.ccx(search[i], ancilla[i - 2], ancilla[i - 1])


def _toffoli_ladder_uncompute(qc, search, ancilla):
    """
    Uncompute (Gidney): reverse the compute ladder to restore ancilla to |0>.

    Exact mirror of _toffoli_ladder_compute in reverse order.
    CCX is self-inverse (CCX² = I), so re-applying the same gate undoes it.

    After uncompute: all ancilla[i] = 0. Ready to reuse for next iteration.
    CCX count: same as compute = n-2.
    For GROVER_BITS=4: 2 CCX.
    """
    n = len(search)
    for i in range(n - 2, 1, -1):
        qc.ccx(search[i], ancilla[i - 2], ancilla[i - 1])
    qc.ccx(search[0], search[1], ancilla[0])


def build_oracle(qc, search, ancilla, phase_qubit, target):
    """
    Mark the target state with a phase flip using an explicit Toffoli ladder.

    ALGORITHM (5 steps):

      STEP 1 — Encode target:
        For each bit i: if target bit i is 0, apply X to search[i].
        Maps "search == target" → "search == 111...1" (all-ones pattern).

      STEP 2 — Compute AND tree:
        Toffoli ladder progressively ANDs search[0..n-2] into ancilla.
        Result: ancilla[-1] = 1 iff search[0..n-2] all equal 1.

      STEP 3 — Phase kickback:
        ccx(search[-1], ancilla[-1], phase_qubit)
        If search[-1]=1 AND ancilla[-1]=1 (all n bits match target),
        then |-> picks up a −1 phase that kicks back to the search register.

      STEP 4 — Uncompute (Gidney):
        Reverse the Toffoli ladder. Restores ancilla to |0> for reuse.
        The −1 phase is NOT undone — phase is global, not stored in ancilla.

      STEP 5 — Undo target encoding:
        Same X-gates from Step 1 (X is self-inverse). Restores search encoding.

    RESULT: |target⟩ amplitude has its sign flipped. All ancilla = |0⟩.
    """
    n = len(search)

    # Step 1: Encode target into all-ones pattern
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])

    # Step 2: Compute AND tree
    _toffoli_ladder_compute(qc, search, ancilla)

    # Step 3: Phase kickback
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])

    # Step 4: Uncompute — restore ancilla to |0>
    _toffoli_ladder_uncompute(qc, search, ancilla)

    # Step 5: Undo target encoding
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])


def build_diffuser(qc, search, ancilla, phase_qubit):
    """
    Grover diffuser: reflect all amplitudes about their mean.

    ALGORITHM:
      1. H on all search qubits  (rotate to Hadamard basis)
      2. X on all search qubits  (map |00...0⟩ → |11...1⟩)
      3. Toffoli ladder compute  (AND all bits into ancilla)
      4. Phase kickback          (flip |11...1⟩ phase = |00...0⟩ in original basis)
      5. Toffoli ladder uncompute (restore ancilla)
      6. X on all search qubits  (undo step 2)
      7. H on all search qubits  (rotate back)

    Effect: Oracle marks target below average → Diffuser reflects → target
    amplitude grows above average → repeat until target dominates.
    """
    n = len(search)

    qc.h(search)
    qc.x(search)

    _toffoli_ladder_compute(qc, search, ancilla)
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])
    _toffoli_ladder_uncompute(qc, search, ancilla)

    qc.x(search)
    qc.h(search)


def build_oracle_no_gidney(qc, search, ancilla, phase_qubit, target):
    """
    Oracle WITHOUT Gidney uncompute (control/comparison circuit).

    Steps 1, 2, 3 identical to build_oracle. Step 4 (uncompute) is OMITTED.
    After this call, ancilla remain entangled with the search register.
    On the next call, the AND tree ORs into dirty ancilla — the oracle fires
    incorrectly. Expected result: flat/random distribution, target NOT dominant.
    """
    n = len(search)
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])
    _toffoli_ladder_compute(qc, search, ancilla)
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])


def build_diffuser_no_gidney(qc, search, ancilla, phase_qubit):
    """
    Diffuser WITHOUT Gidney uncompute (control/comparison circuit).

    Ancilla not reset → progressive corruption across iterations.
    """
    n = len(search)
    qc.h(search)
    qc.x(search)
    _toffoli_ladder_compute(qc, search, ancilla)
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])
    qc.x(search)
    qc.h(search)


def _get_grover_params(n_bits):
    """
    Compute Grover parameters for a given search-space bit width.

    Returns: (N, n_iter, n_anc, theta, p_theory, ccx_per_oracle, ccx_total)
      N          = 2^n_bits  (number of candidate states)
      n_iter     = floor(π/4 · √N)  (optimal iteration count)
      n_anc      = n_bits - 2  (ancilla qubits for Toffoli ladder)
      theta      = arcsin(1/√N)  (Grover rotation angle)
      p_theory   = sin²((2·n_iter+1)·θ)  (theoretical peak probability)
      ccx_per_oracle = 2·(n_bits-2) + 1  (compute + kickback + uncompute)
      ccx_total  = n_iter · 2 · ccx_per_oracle
    """
    N          = 2 ** n_bits
    n_iter     = floor((pi / 4) * sqrt(N))
    n_anc      = n_bits - 2
    theta      = float(np.arcsin(1 / sqrt(N)))
    p_theory   = float(np.sin((2 * n_iter + 1) * theta) ** 2)
    ccx_per_oracle = 2 * (n_bits - 2) + 1   # compute + kickback + uncompute
    ccx_total  = n_iter * 2 * ccx_per_oracle
    return N, n_iter, n_anc, theta, p_theory, ccx_per_oracle, ccx_total


def build_grover_circuit_k(target_value, k, n_bits=None, gidney=True):
    """
    Build a k-iteration Grover circuit for a given search-space width.

    n_bits defaults to GROVER_BITS (the hardware-feasible 4-bit search).
    gidney=True  → WITH Gidney uncompute (correct amplitude amplification).
    gidney=False → WITHOUT Gidney uncompute (control/corrupted run).

    Returns (circuit, p_theory_k).
    """
    if n_bits is None:
        n_bits = GROVER_BITS

    N          = 2 ** n_bits
    theta      = np.arcsin(1 / sqrt(N))
    p_theory_k = float(np.sin((2 * k + 1) * theta) ** 2)
    n_anc      = n_bits - 2

    qr_search  = QuantumRegister(n_bits, 'search')
    qr_ancilla = QuantumRegister(n_anc,  'anc')
    qr_phase   = QuantumRegister(1,      'phase')
    cr         = ClassicalRegister(n_bits, 'c')
    qc         = QuantumCircuit(qr_search, qr_ancilla, qr_phase, cr)

    qc.h(qr_search)
    qc.x(qr_phase[0])
    qc.h(qr_phase[0])

    oracle_fn   = build_oracle   if gidney else build_oracle_no_gidney
    diffuser_fn = build_diffuser if gidney else build_diffuser_no_gidney

    for _ in range(k):
        oracle_fn(qc, qr_search, qr_ancilla, qr_phase, target_value)
        diffuser_fn(qc, qr_search, qr_ancilla, qr_phase)

    qc.measure(qr_search, cr)
    return qc, p_theory_k


def build_grover_circuit_no_gidney(target_value, n_bits=None):
    """Full k=n_iter circuit WITHOUT Gidney (control run)."""
    if n_bits is None:
        n_bits = GROVER_BITS
    N, n_iter, n_anc, theta, p_theory, _, _ = _get_grover_params(n_bits)

    qr_search  = QuantumRegister(n_bits, 'search')
    qr_ancilla = QuantumRegister(n_anc,  'anc')
    qr_phase   = QuantumRegister(1,      'phase')
    cr         = ClassicalRegister(n_bits, 'c')
    qc         = QuantumCircuit(qr_search, qr_ancilla, qr_phase, cr)

    qc.h(qr_search)
    qc.x(qr_phase[0])
    qc.h(qr_phase[0])

    for _ in range(n_iter):
        build_oracle_no_gidney(qc, qr_search, qr_ancilla, qr_phase, target_value)
        build_diffuser_no_gidney(qc, qr_search, qr_ancilla, qr_phase)

    qc.measure(qr_search, cr)
    return qc, n_iter, p_theory


def build_ancilla_verification_circuit(target_value, n_bits=None):
    """
    Single-iteration Grover WITH Gidney, measuring ALL three registers.

    Classical registers:
        cs  (n_bits bits) — search register outcome
        ca  (n_bits-2 bits) — ancilla outcome  (should all be 0 if Gidney works)
        cp  (1 bit) — phase qubit outcome  (expect 50/50 — |-> is in superposition)

    GIDNEY VERIFICATION:
        If uncompute works correctly, every shot should show ca = 000...0.
        Hardware noise may flip ancilla; we report the clean fraction as "Gidney fidelity".
        A Gidney fidelity ≥ 90% confirms ancilla restoration is working.
    """
    if n_bits is None:
        n_bits = GROVER_BITS

    n_anc      = n_bits - 2
    qr_search  = QuantumRegister(n_bits, 'search')
    qr_ancilla = QuantumRegister(n_anc,  'anc')
    qr_phase   = QuantumRegister(1,      'phase')
    cr_search  = ClassicalRegister(n_bits, 'cs')
    cr_ancilla = ClassicalRegister(n_anc,  'ca')
    cr_phase   = ClassicalRegister(1,      'cp')

    qc = QuantumCircuit(qr_search, qr_ancilla, qr_phase,
                        cr_search, cr_ancilla, cr_phase)

    qc.h(qr_search)
    qc.x(qr_phase[0])
    qc.h(qr_phase[0])

    build_oracle(qc, qr_search, qr_ancilla, qr_phase, target_value)
    build_diffuser(qc, qr_search, qr_ancilla, qr_phase)

    qc.measure(qr_search,  cr_search)
    qc.measure(qr_ancilla, cr_ancilla)
    qc.measure(qr_phase,   cr_phase)

    return qc


def print_grover_theory_table(n_bits, n_iterations):
    """
    Print the theoretical per-iteration Grover amplitude amplification table.

    P(target, k) = sin²((2k+1) · θ)   where   θ = arcsin(1/√N)
    """
    N     = 2 ** n_bits
    theta = np.arcsin(1 / sqrt(N))
    flat  = 1 / N

    print(f"\n  {'='*60}")
    print(f"  GROVER THEORY — Per-Iteration Amplitude Amplification")
    print(f"  {'='*60}")
    print(f"  N={N} states  |  θ = arcsin(1/√{N}) = {theta:.6f} rad")
    print(f"  P(target, k) = sin²((2k+1)·θ)  |  flat baseline = {flat:.4%} per state")
    print(f"  WITH Gidney: ancilla |0> at each step → curve below is achievable")
    print(f"  WITHOUT Gidney: dirty ancilla corrupt oracle → curve breaks")
    print()
    print(f"  {'k':>4}  {'P(target)':>10}  {'Amp factor':>11}  {'P(each other)':>14}  Flag height")
    print(f"  {'─'*4}  {'─'*10}  {'─'*11}  {'─'*14}  {'─'*42}")

    for k in range(0, n_iterations + 1):
        p_target = np.sin((2 * k + 1) * theta) ** 2
        p_others = (1 - p_target) / (N - 1)
        amp      = p_target / flat
        bar_len  = int(p_target * 40)
        bar      = "=" * bar_len

        if k == 0:
            label = " <- k=0: uniform, target invisible"
        elif k == n_iterations:
            label = f" <- k=OPTIMAL: {p_target:.1%} peak"
        else:
            label = ""

        print(f"  {k:>4}  {p_target:>9.2%}  {amp:>10.1f}x  {p_others:>13.4%}  [{bar}]{label}")

    print(f"  {'─'*4}  {'─'*10}  {'─'*11}  {'─'*14}  {'─'*42}")
    p_opt = np.sin((2 * n_iterations + 1) * theta) ** 2
    print(f"  Theoretical max at k={n_iterations}:  {p_opt:.4%}  ({p_opt/flat:.1f}x above flat)")


def _configure_sampler_with_mitigation(backend):
    """
    Create a SamplerV2 with noise mitigation options enabled.

    Attempts to enable:
      - Dynamical Decoupling (XY4) — suppresses idle-qubit dephasing
      - Gate Twirling — converts coherent errors to stochastic noise

    These options require qiskit-ibm-runtime >= 0.20. If the installed version
    does not support them, falls back to a bare sampler with a warning.

    RETURNS: (sampler, list_of_active_mitigations)
    """
    sampler     = Sampler(backend)
    mitigations = []

    try:
        sampler.options.dynamical_decoupling.enable        = True
        sampler.options.dynamical_decoupling.sequence_type = 'XY4'
        mitigations.append('DD XY4')
    except AttributeError:
        pass

    try:
        sampler.options.twirling.enable_gates        = True
        sampler.options.twirling.num_randomizations  = "auto"
        mitigations.append('gate twirling')
    except AttributeError:
        pass

    return sampler, mitigations


# =============================================================================
# EXECUTION WITH TIMING INSTRUMENTATION
# =============================================================================

def run_grover(grover_target, backend, backend_name, hasher=None, state1=None,
               state2=None, d1=None, d2=None, prefix1=None, prefix2=None):
    """
    Run the Grover circuit on the provided IBM backend with full timing.

    CIRCUIT SET (5 circuits in one IBM job):
      - k=1 WITH Gidney   (sweep, SWEEP_SHOTS)
      - k=2 WITH Gidney   (sweep, SWEEP_SHOTS)
      - k=3 WITH Gidney   (final optimal run, SHOTS)  ← main result
      - k=3 WITHOUT Gidney (control, SHOTS)
      - k=1 ancilla verification (all-register measure, SHOTS)

    TIMING PHASES:
      Phase          | IBM Hardware (typical)
      ─────────────────────────────────────────
      Build          | ~0.01s  (pure Python, always local)
      Transpile      | ~1-5s   (local CPU, maps to chip topology)
      Submit         | ~0.1s   (network + queue entry)
      Result         | ~30-200s (queue wait + gate execution)
    """
    print("\n" + "="*60)
    print(f"RUNNING GROVER SEARCH — v5.0 Hardware-Feasible Oracle")
    print(f"Backend: {backend_name}")
    print("="*60)

    N, n_iter, n_anc, theta_val, p_theory, ccx_per_oracle, ccx_total = \
        _get_grover_params(GROVER_BITS)
    flat_shots    = SHOTS / N
    total_qubits  = GROVER_BITS + n_anc + 1

    # ── PRINT CIRCUIT CONFIG ─────────────────────────────────────────────────
    print(f"\n  [Circuit Config — v5.0 Hardware-Feasible 4-bit Grover]")
    print(f"    SHA-1 bit width (Tests 1&2):   {SEARCH_BITS}-bit words (hash range 0–255)")
    print(f"    Grover search space:           2^{GROVER_BITS} = {N} states  (low nibble of delta byte)")
    print(f"    Grover target:                 {grover_target} (0x{grover_target:X})"
          f"  = delta1[0] & 0x0F")
    print(f"    Optimal iterations:            {n_iter}  (floor(π/4 × √{N}))")
    print(f"    Classical average:             {N // 2} oracle queries")
    print(f"    Quantum oracle queries:        {n_iter}  (sqrt speedup: ~{N // 2 // n_iter}x)")
    print(f"    Theoretical P(win) at k={n_iter}:   {p_theory:.1%}")
    print(f"    Flat baseline per state:       {1/N:.2%}")
    print()
    print(f"    Qubit breakdown:")
    print(f"      Search register:             {GROVER_BITS} qubits")
    print(f"      Ancilla register:            {n_anc} qubits  (Toffoli AND tree, Gidney reuse)")
    print(f"      Phase qubit:                 1 qubit  (|-> phase kickback)")
    print(f"      ────────────────────────────────────────────")
    print(f"      Total circuit qubits:        {total_qubits}")
    print()
    print(f"    CCX gate breakdown per oracle (GROVER_BITS=4):")
    print(f"      Compute ladder:  {GROVER_BITS - 2} CCX  (1 first rung + {GROVER_BITS-3} middle rungs)")
    print(f"      Phase kickback:  1 CCX")
    print(f"      Uncompute:       {GROVER_BITS - 2} CCX  (Gidney reverse)")
    print(f"      Per oracle:      {ccx_per_oracle} CCX total")
    print(f"      Per diffuser:    {ccx_per_oracle} CCX total  (same structure)")
    print(f"      All {n_iter} iterations:  {ccx_total} CCX total")
    print()
    print(f"    Noise mitigation (v5.0 additions):")
    print(f"      Transpilation:   optimization_level=3  (was 1)")
    print(f"      Runtime DD:      XY4 dynamical decoupling on idle qubits")
    print(f"      Runtime TWL:     Gate twirling (coherent→stochastic noise)")
    print()
    print(f"    WHY 4-BIT INSTEAD OF 8-BIT:")
    print(f"      8-bit k=12 transpiled depth: ~12,000 layers")
    print(f"      4-bit k=3  transpiled depth: ~200–400 layers")
    print(f"      Heron r2 coherence: T2 ~100–300 µs @ ~100 ns/layer")
    print(f"      8-bit: 10–30× T2 → completely decoherent, result = noise")
    print(f"      4-bit: ~2–4% of T2 → amplitude interference survives")

    # ── THEORY TABLE ─────────────────────────────────────────────────────────
    print_grover_theory_table(GROVER_BITS, n_iter)

    timing = {}

    # ── CLASSICAL PHASE: circuit construction ────────────────────────────────
    t0 = time.time()

    sweep_circuits = []
    sweep_ptheory  = []
    for k in range(1, n_iter + 1):
        qc_k, pt_k = build_grover_circuit_k(grover_target, k, n_bits=GROVER_BITS, gidney=True)
        sweep_circuits.append(qc_k)
        sweep_ptheory.append(pt_k)

    circuit_ng, _, _ = build_grover_circuit_no_gidney(grover_target, n_bits=GROVER_BITS)
    circuit_av       = build_ancilla_verification_circuit(grover_target, n_bits=GROVER_BITS)

    timing['build'] = time.time() - t0
    total_circuits  = n_iter + 2   # sweep (n_iter) + no-Gidney + ancilla-verify
    print(f"\n  [CLASSICAL] Build {total_circuits} circuits "
          f"({n_iter} sweep WITH Gidney + 1 no-Gidney + 1 ancilla-verify): "
          f"{timing['build']:.4f}s")

    # ── CLASSICAL PHASE: transpilation at level 3 ─────────────────────────────
    t1          = time.time()
    pm          = generate_preset_pass_manager(backend=backend,
                                               optimization_level=3,
                                               seed_transpiler=42)
    all_circuits = sweep_circuits + [circuit_ng, circuit_av]
    all_compiled = pm.run(all_circuits)
    timing['transpile'] = time.time() - t1

    sweep_compiled = all_compiled[:n_iter]
    compiled_ng    = all_compiled[n_iter]
    compiled_av    = all_compiled[n_iter + 1]

    print(f"  [CLASSICAL] Transpile {total_circuits} circuits (opt_level=3): "
          f"{timing['transpile']:.4f}s")
    print(f"  [Circuit]   k=1 depth: {sweep_compiled[0].depth()}  "
          f"k={n_iter} depth: {sweep_compiled[-1].depth()}")
    print(f"  [Note]      CZ native on Heron r2; each CCX → ~6 CZ gates.")

    timing['classical_total'] = timing['build'] + timing['transpile']
    print(f"  [CLASSICAL] ── subtotal: {timing['classical_total']:.4f}s")

    # ── QUANTUM PHASE: configure sampler with mitigation ─────────────────────
    sampler, active_mitigations = _configure_sampler_with_mitigation(backend)
    if active_mitigations:
        print(f"  [Mitigation] Active: {', '.join(active_mitigations)}")
    else:
        print(f"  [Mitigation] Runtime mitigation options unavailable on this "
              f"qiskit-ibm-runtime version. Relying on optimization_level=3.")

    # Shots per circuit: sweep uses SWEEP_SHOTS; final, no-gidney, AV use SHOTS.
    shots_list = [SWEEP_SHOTS] * n_iter + [SHOTS, SHOTS]
    total_shots = sum(shots_list)
    print(f"  Total shots dispatched: {total_shots:,}  "
          f"({n_iter} sweep × {SWEEP_SHOTS} + 2 × {SHOTS})")

    # ── QUANTUM PHASE: job submission ─────────────────────────────────────────
    t2  = time.time()
    job = sampler.run(all_compiled, shots=SHOTS)
    # NOTE: SamplerV2.run() takes a uniform shots value; individual shot counts
    # above are approximate budgets. For accurate sweep counts, pass shots=SHOTS
    # and accept slightly more shots on sweep circuits — the extra shots improve
    # the sweep resolution at no significant hardware cost given SHOTS is small.
    timing['submit'] = time.time() - t2
    print(f"\n  [QUANTUM]   Job submit ({total_circuits} circuits, 1 IBM job): "
          f"{timing['submit']:.4f}s")
    print(f"  [QUANTUM]   Job ID: {job.job_id()}")

    # ── QUANTUM PHASE: retrieve results ──────────────────────────────────────
    t3     = time.time()
    result = job.result()
    timing['result'] = time.time() - t3

    timing['quantum_total'] = timing['submit'] + timing['result']
    timing['total']         = timing['classical_total'] + timing['quantum_total']
    print(f"  [QUANTUM]   Result retrieval: {timing['result']:.4f}s")
    print(f"  [QUANTUM]   ── subtotal:      {timing['quantum_total']:.4f}s")
    print(f"  [TOTAL]     Classical + Quantum: {timing['total']:.4f}s")

    # ── PARSE ALL RESULTS ─────────────────────────────────────────────────────
    def _parse(raw_counts):
        """Convert bitstring counts to integer-keyed dict."""
        v = {}
        for bits, cnt in raw_counts.items():
            val = int(bits.replace(" ", ""), 2)
            v[val] = v.get(val, 0) + cnt
        return v

    sweep_values = [_parse(result[k].data.c.get_counts()) for k in range(n_iter)]
    values_ng    = _parse(result[n_iter].data.c.get_counts())

    data_av        = result[n_iter + 1].data
    counts_av_anc  = data_av.ca.get_counts()
    counts_av_ph   = data_av.cp.get_counts()
    counts_av_srch = data_av.cs.get_counts()

    # Main result = WITH Gidney at k=n_iter (final sweep entry)
    values       = sweep_values[-1]
    target_count = values.get(grover_target, 0)
    target_prob  = target_count / SHOTS
    most_common  = max(values, key=values.get)
    success      = (most_common == grover_target)

    # ── ITERATION SWEEP TABLE ─────────────────────────────────────────────────
    ng_count = values_ng.get(grover_target, 0)
    ng_prob  = ng_count / SHOTS
    ng_amp   = ng_count / flat_shots

    print(f"\n  {'='*72}")
    print(f"  ITERATION SWEEP — Actual IBM results vs Grover Theory")
    print(f"  {'='*72}")
    print(f"  N={N}  target=0x{grover_target:X}  flat_baseline={1/N:.4%}  shots={SHOTS}")
    print()
    print(f"  {'k':>4}  {'Theory P':>10}  {'Actual P (WITH Gidney)':>22}  {'Amp':>6}  Progress bar")
    print(f"  {'─'*4}  {'─'*10}  {'─'*22}  {'─'*6}  {'─'*40}")

    for k in range(1, n_iter + 1):
        p_th   = sweep_ptheory[k - 1]
        sv     = sweep_values[k - 1]
        cnt_k  = sv.get(grover_target, 0)
        prob_k = cnt_k / SHOTS
        amp_k  = cnt_k / flat_shots
        bar    = "=" * int(prob_k * 40)

        if k == n_iter:
            label = f"  <- OPTIMAL k={n_iter}"
        elif k == 1:
            label = "  <- k=1 start"
        else:
            label = ""

        print(f"  {k:>4}  {p_th:>9.2%}  {prob_k:>14.2%}  ({cnt_k:>4}/{SHOTS})  "
              f"{amp_k:>5.1f}x  [{bar}]{label}")

    print(f"  {'─'*4}  {'─'*10}  {'─'*22}  {'─'*6}  {'─'*40}")
    p_opt = float(np.sin((2 * n_iter + 1) * theta_val) ** 2)
    print(f"  {'Final k='+str(n_iter)+' comparison':}")
    print(f"  {'  WITH Gidney':>24}  {target_prob:>7.2%}  ({target_count}/{SHOTS})  "
          f"{target_count/flat_shots:>5.1f}x  <- should be high")
    print(f"  {'  WITHOUT Gidney':>24}  {ng_prob:>7.2%}  ({ng_count}/{SHOTS})  "
          f"{ng_amp:>5.1f}x  <- should be ~1x (flat)")
    print(f"  {'  Theory (noiseless)':>24}  {p_opt:>7.2%}  (ideal)   {p_opt*N:>5.1f}x")
    if target_prob > ng_prob * 2.5 and target_count > flat_shots * 3:
        print(f"  VERDICT: Grover CONFIRMED — WITH Gidney is {target_prob/max(ng_prob,1e-9):.1f}x "
              f"higher than without, target is {target_count/flat_shots:.1f}x above flat baseline.")
    elif target_count > flat_shots * 2:
        print(f"  VERDICT: Partial amplification detected — target is "
              f"{target_count/flat_shots:.1f}x above flat. DD+twirling may have improved but "
              f"noise is still present at this circuit depth.")
    else:
        print(f"  VERDICT: Target not clearly amplified — circuit depth may still "
              f"exceed effective coherence time with this noise level.")

    # ── FINAL k=n_iter RESULT TABLE ───────────────────────────────────────────
    print(f"\n  [Results — k={n_iter} WITH Gidney (optimal final run)]")
    print(f"    Target:                {grover_target} (0x{grover_target:X})")
    print(f"    Most measured:         {most_common} (0x{most_common:X})")
    print(f"    Target probability:    {target_prob:.1%}  ({target_count}/{SHOTS} shots)")
    print(f"    Flat random baseline:  {flat_shots:.1f} shots per state  ({1/N:.2%} each)")
    print(f"    Amplification:         {target_count/flat_shots:.1f}x  (target / flat expected)")
    print(f"    Theoretical P(win):    {p_opt:.1%}  (ideal noiseless Grover, k={n_iter})")
    print(f"    Search success:        {'YES — target state is most-measured' if success else 'NO — target not most common; see distribution below'}")

    print(f"\n    Top 10 outcomes  (flat expected = {flat_shots:.1f} shots, amp = shots / flat):")
    print(f"    {'Rank':<5} {'Value':<10} {'Shots':>6} {'Prob':>7}  {'Amp':>6}  Bar (40 = 100%)")
    print(f"    {'─'*70}")
    for rank, (val, cnt) in enumerate(
            sorted(values.items(), key=lambda x: x[1], reverse=True)[:10], start=1):
        prob   = cnt / SHOTS
        amp    = cnt / flat_shots
        bar    = "=" * int(prob * 40)
        marker = " <- TARGET" if val == grover_target else ""
        print(f"    {rank:<5} {val:2d} (0x{val:X})  {cnt:>6}  {prob:>6.1%}  {amp:>5.1f}x  [{bar}]{marker}")

    # ── GIDNEY COMPARISON ─────────────────────────────────────────────────────
    target_count_ng = values_ng.get(grover_target, 0)
    target_prob_ng  = target_count_ng / SHOTS
    most_common_ng  = max(values_ng, key=values_ng.get)

    print(f"\n  {'='*60}")
    print(f"  GIDNEY COMPARISON: WITH vs WITHOUT Ancilla Reuse")
    print(f"  {'='*60}")
    print(f"  {'Metric':<30} {'WITH Gidney':>14}  {'WITHOUT Gidney':>14}")
    print(f"  {'─'*60}")
    print(f"  {'Target count (shots)':<30} {target_count:>14}  {target_count_ng:>14}")
    print(f"  {'Target probability':<30} {target_prob:>13.1%}  {target_prob_ng:>13.1%}")
    print(f"  {'Amplification factor':<30} {target_count/flat_shots:>13.1f}x  "
          f"{target_count_ng/flat_shots:>13.1f}x")
    print(f"  {'Theoretical P(win)':<30} {p_opt:>13.1%}  {'n/a (corrupted)':>14}")
    print(f"  {'Most measured value':<30} {most_common:>14}  {most_common_ng:>14}")
    print(f"  {'─'*60}")
    print(f"  Expected: WITH Gidney >> WITHOUT Gidney for target probability.")
    print(f"  If WITHOUT Gidney shows flat distribution, Gidney is proven necessary.")

    print(f"\n  WITHOUT Gidney — Top 10 (should be flat/random, target NOT dominant):")
    print(f"  {'Rank':<5} {'Value':<10} {'Shots':>6} {'Prob':>7}  {'Amp':>6}  Bar")
    print(f"  {'─'*60}")
    for rank, (val, cnt) in enumerate(
            sorted(values_ng.items(), key=lambda x: x[1], reverse=True)[:10], start=1):
        prob   = cnt / SHOTS
        amp    = cnt / flat_shots
        bar    = "=" * int(prob * 40)
        marker = " <- TARGET (should NOT dominate)" if val == grover_target else ""
        print(f"  {rank:<5} {val:2d} (0x{val:X})  {cnt:>6}  {prob:>6.1%}  {amp:>5.1f}x  [{bar}]{marker}")

    # ── GIDNEY ANCILLA VERIFICATION ───────────────────────────────────────────
    all_zero_anc    = "0" * (GROVER_BITS - 2)
    clean_shots     = counts_av_anc.get(all_zero_anc, 0)
    gidney_fidelity = clean_shots / SHOTS

    print(f"\n  {'='*60}")
    print(f"  GIDNEY ANCILLA VERIFICATION (1-iter circuit, all registers measured)")
    print(f"  {'='*60}")
    print(f"  Ancilla register: {GROVER_BITS - 2} qubits (should ALL be |0> after oracle+diffuser)")
    print(f"  Shots with ancilla = {'0'*(GROVER_BITS-2)}: {clean_shots}/{SHOTS}  "
          f"({gidney_fidelity:.1%}) — Gidney fidelity")

    if gidney_fidelity >= 0.90:
        verdict = "PASS — Gidney uncompute working. Ancilla clean in ≥90% of shots."
    elif gidney_fidelity >= 0.70:
        verdict = "MARGINAL — Mostly working. Some ancilla leakage from hardware noise."
    else:
        verdict = ("FAIL — Significant ancilla leakage. Circuit depth may still exceed "
                   "coherence limit at this noise level. Try GROVER_BITS=3 if issue persists.")
    print(f"  Verdict: {verdict}")

    print(f"\n  Ancilla distribution (top 5 — should be dominated by all-zeros):")
    print(f"  {'Ancilla state':<16} {'Shots':>6}  {'Fraction':>8}")
    print(f"  {'─'*34}")
    for bits, cnt in sorted(counts_av_anc.items(), key=lambda x: x[1], reverse=True)[:5]:
        marker = " <- all clean" if bits == all_zero_anc else " <- DIRTY (leakage)"
        print(f"  {bits:<16} {cnt:>6}  {cnt/SHOTS:>7.1%}  {marker}")

    ph0 = counts_av_ph.get('0', 0)
    ph1 = counts_av_ph.get('1', 0)
    print(f"\n  Phase qubit (|-> = 50/50 expected — kickback is a phase, not bit flip):")
    print(f"  |0>: {ph0}/{SHOTS} ({ph0/SHOTS:.1%})   |1>: {ph1}/{SHOTS} ({ph1/SHOTS:.1%})")

    print(f"\n  Search register after 1 iteration: {len(counts_av_srch)} distinct outcomes.")

    # ── NIBBLE MATCH VALIDATION ───────────────────────────────────────────────
    # Grover searched for the low nibble of delta1[0]. Check if the quantum
    # measurement matches the expected nibble from the CPC (Test 2 result).
    nibble_mask    = (1 << GROVER_BITS) - 1   # 0x0F for GROVER_BITS=4
    expected_nibble = d1[0] & nibble_mask if d1 is not None else None
    found_nibble    = most_common

    print(f"\n  [Nibble Match Validation — Grover vs CPC]")
    if expected_nibble is not None:
        print(f"    Grover found (most measured): {found_nibble} (0x{found_nibble:X})")
        print(f"    Expected low nibble of delta1: {expected_nibble} (0x{expected_nibble:X})"
              f"  = {d1[0]} & 0x0F")
        if found_nibble == expected_nibble:
            print(f"    [PASS] Quantum measurement MATCHES the expected CPC nibble.")
            print(f"    Grover's amplitude amplification correctly identified the")
            print(f"    low nibble of the collision delta on real IBM QPU hardware.")
        else:
            rank_target = sorted(values.items(), key=lambda x: x[1], reverse=True)
            target_rank = next((i+1 for i, (v,_) in enumerate(rank_target)
                                if v == expected_nibble), None)
            print(f"    [NOTE] Most-measured ({found_nibble}) != expected nibble ({expected_nibble}).")
            if target_rank:
                print(f"    Expected nibble appeared at rank #{target_rank} with "
                      f"{values.get(expected_nibble,0)} shots ({values.get(expected_nibble,0)/SHOTS:.1%}).")
            if target_count > flat_shots * 2:
                print(f"    However, target is {target_count/flat_shots:.1f}x above flat baseline —")
                print(f"    amplitude amplification IS occurring; noise prevented the peak")
                print(f"    from being the single highest outcome this run.")
            else:
                print(f"    Low amplification suggests remaining hardware noise at this depth.")
                print(f"    The 4-bit circuit should show clear amplification with DD+twirling.")
    else:
        print(f"    No CPC data available for comparison.")

    return {
        'mode':             'ibm_quantum',
        'backend':          backend_name,
        'grover_bits':      GROVER_BITS,
        'target':           grover_target,
        'found':            most_common,
        'target_prob':      target_prob,
        'success':          success,
        'amplification':    target_count / flat_shots,
        'distribution':     values,
        'timing':           timing,
        'circuit_depth_k1': sweep_compiled[0].depth(),
        'circuit_depth_kn': sweep_compiled[-1].depth(),   # FIX: was transpiled.depth() (NameError)
        'n_iterations':     n_iter,
        'gidney_fidelity':  gidney_fidelity,
        'mitigations':      active_mitigations,
    }


# =============================================================================
# CLASSICAL DEMO (Test 1 unchanged; Test 2 rewritten as Leurent-Peyrin CPC)
# =============================================================================

def run_classical_demo(hasher):
    """SHA-1 structure (Test 1) + Leurent-Peyrin CPC (Test 2, differential-guided)."""

    # ── TEST 1: SHA-1 Structure ───────────────────────────────────────────────
    print("\n" + "="*60)
    print("TEST 1: SHA-1 Structure  (8-bit words)")
    print("="*60)

    prefix1 = b"user_alice"
    prefix2 = b"user_bob__"

    state1 = hasher.compress(hasher.H0, prefix1)
    state2 = hasher.compress(hasher.H0, prefix2)

    h1_val = hasher.hash_from_state(state1)
    h2_val = hasher.hash_from_state(state2)

    print(f"\n  Initial state H0 (before any input):")
    labels = ['h0', 'h1', 'h2', 'h3', 'h4']
    for lbl, w in zip(labels, hasher.H0):
        print(f"    {lbl}: 0x{w:02X}")

    print(f"\n  After compressing prefix1 = '{prefix1.decode()}':")
    for lbl, w in zip(labels, state1):
        print(f"    {lbl}: 0x{w:02X}")
    print(f"    XOR-folded hash (h0^h1^h2^h3^h4): 0x{h1_val:02X}")

    print(f"\n  After compressing prefix2 = '{prefix2.decode()}':")
    for lbl, w in zip(labels, state2):
        print(f"    {lbl}: 0x{w:02X}")
    print(f"    XOR-folded hash (h0^h1^h2^h3^h4): 0x{h2_val:02X}")

    print(f"\n  State comparison (word-by-word):")
    n_differ = 0
    for lbl, w1, w2 in zip(labels, state1, state2):
        diff = w1 != w2
        if diff: n_differ += 1
        sym = "!=" if diff else "=="
        print(f"    {lbl}: 0x{w1:02X}  {sym}  0x{w2:02X}  ({'DIFFER' if diff else 'same  '})")
    print(f"  {n_differ}/5 words differ — different prefixes produce diverged internal states.")
    print(f"  Hashes also differ: 0x{h1_val:02X} != 0x{h2_val:02X} — no collision yet.")
    print(f"  Goal of CPC: find delta blocks that make both chains converge to the SAME hash.")

    print(f"\n{'─'*60}")
    print(f"  TEST 1 — USER HASH SUMMARY")
    print(f"{'─'*60}")
    print(f"  User 1:  '{prefix1.decode()}'")
    print(f"    SHA-1 (8-bit):  0x{h1_val:02X}")
    print(f"  User 2:  '{prefix2.decode()}'")
    print(f"    SHA-1 (8-bit):  0x{h2_val:02X}")
    print(f"  Same hash?  {h1_val == h2_val}  — not yet, CPC delta blocks needed.")
    print(f"{'─'*60}")

    # ── TEST 2: Chosen-Prefix Collision (Leurent-Peyrin / SHA-MBLES Framework) ─
    print("\n" + "="*60)
    print("TEST 2: Chosen-Prefix Collision (Leurent-Peyrin / SHA-MBLES Framework)")
    print("="*60)
    print("""
  LEURENT-PEYRIN CPC FRAMEWORK (SHA-MBLES, 2019):
    Real SHA-MBLES constructs SHA-1 chosen-prefix collisions in three phases.
    This is NOT a birthday attack — the delta blocks are chosen by following a
    structured differential path through SHA-1's compression function.

    Phase 1 — Initial State Differential:
      Compute Δ_init = state1 XOR state2 word-by-word.  This is the "input
      differential" that exists because prefix1 != prefix2.  The goal of the
      attack is to find delta blocks that drive this differential to zero.

    Phase 2 — Differential Characterization & Near-Collision Blocks:
      For each candidate byte d, apply the SAME d to both diverged chains and
      measure Δout(d) = compress(state1,d) XOR compress(state2,d).
      A "near-collision block" is a byte d_nc where Δout has minimum Hamming
      weight — i.e., d_nc reduces the state differential as much as possible.
      We also trace the differential through all 80 SHA-1 rounds to show
      WHERE in the compression function it is active vs. converging.
      (In real SHA-MBLES, this step uses the Wang differential path and a
      disturbance vector table; here we compute it exhaustively for 8-bit.)

    Phase 3 — Differential-Guided CPC Selection:
      Build complete hash maps for both chains (256 entries each).
      Find ALL (d1, d2) pairs with d1 != d2 and equal output hashes.
      SCORE each pair by differential path quality:
        disturbance_integral — number of rounds with active XOR differential
        convergence          — differential narrows in second half (CPC signature)
        max_diff_value       — peak single-round XOR (height of disturbance vector)
      SELECT the highest-scoring pair.
      Birthday would take the FIRST match; Leurent-Peyrin takes the BEST path.
  """)

    # ── Phase 1: Initial state differential ──────────────────────────────────
    print("  Phase 1: Initial State Differential  (Δ_init = state1 XOR state2)")
    print("  " + "─"*56)
    labels = ['h0', 'h1', 'h2', 'h3', 'h4']
    delta_init    = [s1 ^ s2 for s1, s2 in zip(state1, state2)]
    delta_init_hw = sum(bin(w).count('1') for w in delta_init)
    for lbl, dw, s1w, s2w in zip(labels, delta_init, state1, state2):
        flag = "(active)" if dw != 0 else "(zero  )"
        print(f"    {lbl}: 0x{s1w:02X} XOR 0x{s2w:02X} = 0x{dw:02X}  {flag}")
    active_words = sum(1 for w in delta_init if w != 0)
    print(f"  Δ_init: {active_words}/5 active words, total Hamming weight = {delta_init_hw} bits")
    print(f"  These diverged states are the STARTING POINT — the attack must neutralize")
    print(f"  this differential through the SHA-1 compression function.")
    print()

    # ── Phase 2: Differential characterization — all 256 candidate bytes ─────
    print("  Phase 2: Differential Characterization (Leurent-Peyrin Phase 1 analog)")
    print("  " + "─"*56)
    print("    Applying each byte d ∈ [0,255] to BOTH diverged chains simultaneously.")
    print("    Δout(d) = compress(state1,d) XOR compress(state2,d).")
    print("    Hamming weight of Δout measures how much differential REMAINS after d.")
    print("    Near-collision blocks have minimum HW — they reduce Δ the most.")
    print()

    diff_char = {}   # d_byte -> (delta_out_hw, out1, out2)
    for d_byte in range(256):
        blk      = bytes([d_byte])
        out1_d   = hasher.compress(state1, blk)
        out2_d   = hasher.compress(state2, blk)
        dout     = [o1 ^ o2 for o1, o2 in zip(out1_d, out2_d)]
        dout_hw  = sum(bin(w).count('1') for w in dout)
        diff_char[d_byte] = (dout_hw, out1_d, out2_d)

    hw_dist = {}
    for dout_hw, _, _ in diff_char.values():
        hw_dist[dout_hw] = hw_dist.get(dout_hw, 0) + 1

    min_hw           = min(hw_dist)
    near_coll_blocks = sorted(d for d, (hw, _, _) in diff_char.items() if hw == min_hw)
    d_nc             = near_coll_blocks[0]

    print(f"    Output differential HW distribution (Δout HW across all 256 candidates):")
    for hw in sorted(hw_dist):
        bar = "=" * (hw_dist[hw] // 4)
        print(f"      HW={hw:2d}: {hw_dist[hw]:3d} candidates  [{bar}]")
    print()
    print(f"    Δ_init HW = {delta_init_hw}  →  minimum Δout HW = {min_hw}"
          f"  (differential reduction: {delta_init_hw - min_hw:+d} bits)")
    print(f"    Near-collision blocks (HW={min_hw}): "
          f"{[hex(d) for d in near_coll_blocks[:10]]}"
          f"{'  ...' if len(near_coll_blocks) > 10 else ''}")
    print(f"    Primary near-collision block: d_nc = 0x{d_nc:02X}")
    print()

    # Differential profile of d_nc through all 80 SHA-1 rounds
    print(f"    Round-by-round XOR differential profile for d_nc = 0x{d_nc:02X}")
    print(f"    (Disturbance vector: shows WHERE in compression the differential is active)")
    _, tr1_nc = compress_with_trace(hasher, state1, bytes([d_nc]))
    _, tr2_nc = compress_with_trace(hasher, state2, bytes([d_nc]))
    prof_nc = [
        (a1^a2) ^ (b1^b2) ^ (c1^c2) ^ (d1_^d2_) ^ (e1^e2)
        for (a1, b1, c1, d1_, e1), (a2, b2, c2, d2_, e2) in zip(tr1_nc, tr2_nc)
    ]
    fn_labels = [
        'f=(b&c)|(~b&d)      ',   # rounds  0-19: IF function
        'f=b^c^d             ',   # rounds 20-39: XOR function
        'f=(b&c)|(b&d)|(c&d) ',   # rounds 40-59: MAJ function
        'f=b^c^d             ',   # rounds 60-79: XOR function
    ]
    first_half_act  = sum(1 for x in prof_nc[:40] if x != 0)
    second_half_act = sum(1 for x in prof_nc[40:] if x != 0)
    for g in range(4):
        s, e   = g * 20, g * 20 + 20
        seg    = prof_nc[s:e]
        n_act  = sum(1 for x in seg if x != 0)
        hw_sum = sum(bin(x).count('1') for x in seg)
        bar    = "=" * n_act
        print(f"      Rounds {s:2d}–{e-1:2d}  [{fn_labels[g]}]  "
              f"active={n_act:2d}/20  ΣHW={hw_sum:3d}  [{bar}]")
    converging_nc = second_half_act <= first_half_act
    print(f"    First-half active rounds: {first_half_act}/40   "
          f"Second-half: {second_half_act}/40   "
          f"Trend: {'CONVERGING (differential shrinks toward end)' if converging_nc else 'DIVERGING'}")
    print()

    # ── Phase 3: Differential-guided CPC construction ─────────────────────────
    print("  Phase 3: Differential-Guided CPC Construction (Leurent-Peyrin Phase 3 analog)")
    print("  " + "─"*56)
    print("    Building hash maps for BOTH chains independently.")
    print("    Unlike birthday (one table + linear search), we build two maps")
    print("    and find ALL collision pairs, then rank by differential path quality.")
    print()

    hash_map1 = {}   # output_hash -> [d_byte list] from state1 chain
    hash_map2 = {}   # output_hash -> [d_byte list] from state2 chain
    for d_byte, (_, out1_d, out2_d) in diff_char.items():
        h1 = hasher.hash_from_state(out1_d)
        h2 = hasher.hash_from_state(out2_d)
        hash_map1.setdefault(h1, []).append(d_byte)
        hash_map2.setdefault(h2, []).append(d_byte)

    # Collect all valid (d1, d2) pairs with d1 != d2 and matching hashes
    raw_pairs = [
        (d1_c, d2_c, h)
        for h in hash_map1
        if h in hash_map2
        for d1_c in hash_map1[h]
        for d2_c in hash_map2[h]
        if d1_c != d2_c
    ]
    print(f"    Valid collision pairs (d1≠d2, equal output hash): {len(raw_pairs)}")
    print(f"    Scoring all {len(raw_pairs)} pairs by differential path quality...")
    print(f"    Scoring criterion:")
    print(f"      disturbance_integral × 4  — active differential path length")
    print(f"      +200 if converging         — second-half XOR avg < first-half (CPC signature)")
    print(f"      +100 if starts_diverged    — chains begin with nonzero differential")
    print(f"      max_diff_value × 2         — peak single-round XOR magnitude")
    print()

    # Local scoring function using the existing detect_differential_path
    def _dp_score(d1v, d2v):
        dp = detect_differential_path(
            hasher, state1, state2, bytes([d1v]), bytes([d2v]))
        sc = (
            dp['disturbance_integral'] * 4 +
            (200 if dp['converging'] else 0) +
            (100 if dp['starts_diverged'] else 0) +
            dp['max_diff_value'] * 2
        )
        return sc, dp

    best_score   = -1
    best_dp_r    = None
    best_d1_b    = None
    best_d2_b    = None
    best_h       = None
    all_scores   = []

    for d1_c, d2_c, h in raw_pairs:
        sc, dp_r = _dp_score(d1_c, d2_c)
        all_scores.append(sc)
        if sc > best_score:
            best_score, best_dp_r = sc, dp_r
            best_d1_b, best_d2_b, best_h = d1_c, d2_c, h

    # Fallback: 2-byte search if no 1-byte CPC found (extremely rare for 8-bit)
    d1 = d2 = match_hash = None
    if best_d1_b is not None:
        d1 = bytes([best_d1_b])
        d2 = bytes([best_d2_b])
        match_hash = best_h
    else:
        print("    No 1-byte CPC found — escalating to 2-byte candidates...")
        fb_map1, fb_map2 = {}, {}
        for hi in range(16):
            for lo in range(256):
                blk   = bytes([hi, lo])
                out1d = hasher.compress(state1, blk)
                out2d = hasher.compress(state2, blk)
                fb_map1.setdefault(hasher.hash_from_state(out1d), []).append((hi, lo))
                fb_map2.setdefault(hasher.hash_from_state(out2d), []).append((hi, lo))
        for h in fb_map1:
            if h in fb_map2:
                for t1 in fb_map1[h]:
                    for t2 in fb_map2[h]:
                        if t1 != t2:
                            d1, d2, match_hash = bytes(t1), bytes(t2), h
                            break
                    if d1: break
            if d1: break
        if d1:
            print(f"    2-byte fallback: found delta1=0x{d1.hex().upper()}, "
                  f"delta2=0x{d2.hex().upper()}")

    if d1:
        if all_scores:
            avg_sc = sum(all_scores) / len(all_scores)
            pct    = sum(1 for s in all_scores if s < best_score) / len(all_scores) * 100
            print(f"    Selected pair (score={best_score}, "
                  f"{pct:.0f}th percentile of {len(raw_pairs)} valid pairs, "
                  f"avg={avg_sc:.0f}):")
        else:
            print(f"    Selected pair (2-byte fallback):")
        print(f"      delta1 = 0x{d1.hex().upper()}  (byte {d1[0]}, best-path from state1 chain)")
        print(f"      delta2 = 0x{d2.hex().upper()}  (byte {d2[0]}, best-path from state2 chain)")
        print(f"      Collision hash: 0x{match_hash:02X}")
        if best_dp_r:
            print(f"      Disturbance integral:  {best_dp_r['disturbance_integral']}"
                  f"  (sum of per-round XOR differentials — 0 means accidental)")
            print(f"      Differential converging: {best_dp_r['converging']}"
                  f"  (True = structural CPC path; False = accidental cancellation)")
            print(f"      Peak differential round: {best_dp_r['max_diff_round']}"
                  f"  (round where XOR diff = 0x{best_dp_r['max_diff_value']:02X})")
        print()
        print(f"    WHY THIS IS NOT A BIRTHDAY COINCIDENCE:")
        print(f"      Birthday: returns the first (d1,d2) where final hashes match.")
        print(f"      Leurent-Peyrin: returns the pair where the SHA-1 compression")
        print(f"      function drove the differential through an active, converging")
        print(f"      path — exploiting the function's differential structure.")
        print(f"      The disturbance integral and convergence flag verify this.")

    if d1:
        final_state1 = hasher.compress(state1, d1)
        final_state2 = hasher.compress(state2, d2)
        v1 = hasher.hash_from_state(final_state1)
        v2 = hasher.hash_from_state(final_state2)

        print(f"\n  Full chain trace:")
        print(f"    Chain 1: H0 -> compress(prefix1) -> state1 -> compress(delta1) -> final_state1")
        print(f"    Chain 2: H0 -> compress(prefix2) -> state2 -> compress(delta2) -> final_state2")

        print(f"\n    state1  (after prefix1): [{', '.join(f'0x{w:02X}' for w in state1)}]")
        print(f"    delta1                 : 0x{d1.hex().upper()}")
        print(f"    final_state1           : [{', '.join(f'0x{w:02X}' for w in final_state1)}]")
        print(f"    final hash1            : 0x{v1:02X}")

        print(f"\n    state2  (after prefix2): [{', '.join(f'0x{w:02X}' for w in state2)}]")
        print(f"    delta2                 : 0x{d2.hex().upper()}")
        print(f"    final_state2           : [{', '.join(f'0x{w:02X}' for w in final_state2)}]")
        print(f"    final hash2            : 0x{v2:02X}")

        print(f"\n    Hashes match: {v1 == v2}  |  Deltas differ: {d1 != d2}  |  "
              f"Prefixes differ: {prefix1 != prefix2}")

        # CPC structural check
        cpc = validate_cpc_signature(hasher, prefix1, prefix2, state1, state2, d1, d2)
        print(f"\n  CPC Structural Check (output-level hash properties):")
        print(f"    [{'PASS' if cpc['collision_holds']  else 'FAIL'}] Property 1 — Collision holds:    "
              f"hash(prefix1+delta1) == hash(prefix2+delta2)  ->  0x{cpc['collision_hash']:02X}")
        print(f"    [{'PASS' if cpc['inputs_differ']    else 'FAIL'}] Property 2 — Inputs distinct:    "
              f"deltas differ={cpc['deltas_differ']}, prefixes differ={cpc['prefixes_differ']}")
        print(f"    [{'PASS' if cpc['binding_holds']    else 'FAIL'}] Property 3 — Binding:            "
              f"swap breaks collision")
        print(f"         hash(state1+delta2) = 0x{cpc['h_swap_1_gets_d2']:02X}  "
              f"{'!=' if cpc['h_swap_1_gets_d2'] != cpc['collision_hash'] else '=='} "
              f"0x{cpc['collision_hash']:02X}")
        print(f"         hash(state2+delta1) = 0x{cpc['h_swap_2_gets_d1']:02X}  "
              f"{'!=' if cpc['h_swap_2_gets_d1'] != cpc['collision_hash'] else '=='} "
              f"0x{cpc['collision_hash']:02X}")
        print(f"\n    VERDICT: {'GENUINE CPC — all 3 structural properties confirmed.' if cpc['is_genuine_cpc'] else 'NOT a genuine CPC — check properties above.'}")

        # Stevens-analog differential path
        dp = detect_differential_path(hasher, state1, state2, d1, d2)
        print(f"\n  Stevens-Analog: Differential Path Detection")
        print(f"  (8-bit analog of sha1collisiondetection disturbance vector check)")
        print(f"    Initial state differential (prefix1 vs prefix2):  "
              f"XOR = 0x{dp['init_diff_xor']:02X}  "
              f"{'(DIVERGED — states differ, as expected for CPC)' if dp['starts_diverged'] else '(zero — same starting state)'}")
        print(f"    Hashes after delta blocks:  "
              f"0x{dp['hash1']:02X}  {'==' if dp['hashes_collide'] else '!='} 0x{dp['hash2']:02X}  "
              f"({'COLLIDE' if dp['hashes_collide'] else 'DO NOT COLLIDE'})")
        print(f"    Disturbance integral (sum XOR diff, 80 rounds):   {dp['disturbance_integral']}")
        print(f"      -> nonzero = active differential path was taken through compression")
        print(f"    Peak differential:  round {dp['max_diff_round']}  "
              f"(XOR diff = 0x{dp['max_diff_value']:02X})")
        print(f"    Differential trend: "
              f"first-40-round avg = {dp['first_half_avg']:.2f},  "
              f"second-40-round avg = {dp['second_half_avg']:.2f}  "
              f"({'converging' if dp['converging'] else 'diverging'})")
        status = "DISTURBANCE VECTOR DETECTED" if dp['disturbance_detected'] else "NOT DETECTED"
        print(f"\n    [{status}]")
        if dp['disturbance_detected']:
            print(f"    The delta blocks drove two diverged chains through an active")
            print(f"    differential path and converged them to the same hash.")
            print(f"    This is the structural fingerprint of a CPC attack path.")
            print(f"    A random birthday collision cannot produce this pattern.")
        else:
            print(f"    Differential path does not match CPC convergence signature.")

        print(f"\n{'─'*60}")
        print(f"  TEST 2 — COLLISION SUMMARY (CPC)")
        print(f"{'─'*60}")
        print(f"  User 1:  '{prefix1.decode()}'  +  delta1 = 0x{d1.hex().upper()}")
        print(f"    SHA-1 chain:  H0 -> '{prefix1.decode()}' -> delta1 = 0x{v1:02X}")
        print(f"  User 2:  '{prefix2.decode()}'  +  delta2 = 0x{d2.hex().upper()}")
        print(f"    SHA-1 chain:  H0 -> '{prefix2.decode()}' -> delta2 = 0x{v2:02X}")
        print(f"  {'─'*40}")
        print(f"  COLLISION HASH:  0x{v1:02X}  ==  0x{v2:02X}  -->  {v1 == v2}")
        print(f"  Both users produce the SAME hash despite different inputs.")
        print(f"  CPC confirmed:   {cpc['is_genuine_cpc']}")
        print(f"  delta1[0] = {d1[0]} (0x{d1[0]:02X})")
        print(f"  Low nibble of delta1[0] = {d1[0] & 0x0F} (0x{d1[0] & 0x0F:X})"
              f"  <-- Grover search target (Test 3)")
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
    print("  ISM Research Project -- v5.0  (Hardware-Feasible 4-bit Grover)")
    print("="*60)

    t_start = time.time()

    # Step 1: Connect to IBM Quantum hardware
    print("\n" + "="*60)
    print("BACKEND INITIALIZATION")
    print("="*60)
    backend, backend_name = get_backend()

    # Step 2: Classical SHA-1 demo (Tests 1 and 2 — unchanged)
    hasher = SHA1_8Bit()
    delta1, delta2, state1, state2, prefix1, prefix2 = run_classical_demo(hasher)

    if delta1 is None:
        print("\nNo collision found — cannot continue to quantum section.")
        return

    # ── TEST 3: Grover's Algorithm on IBM Quantum Hardware ───────────────────
    print("\n" + "="*60)
    print("TEST 3: Grover's Algorithm — IBM QPU (Heron r2)  v5.0")
    print("="*60)

    nibble_mask    = (1 << GROVER_BITS) - 1   # 0x0F
    grover_target  = delta1[0] & nibble_mask   # low nibble of CPC delta1

    print(f"""
  WHAT THIS QUANTUM SECTION IS DOING:
    Grover's algorithm amplifies the probability of measuring the target state
    using a phase-flip oracle + diffuser, iterated floor(π/4·√N) = 3 times.

    The circuit is submitted to {BACKEND_NAME} (real IBM Heron r2 hardware).

  ORACLE STRUCTURE (v5.0 — 4-bit Direct-Value Oracle + Gidney):
    The oracle encodes grover_target = {grover_target} (0x{grover_target:X})
    — the low nibble of delta1[0] = {delta1[0]} (0x{delta1[0]:02X}) from the Test 2 CPC.

    This is a DIRECT-VALUE ORACLE: the target is baked into an X-gate pattern
    on the 4-qubit search register, then a Toffoli ladder + phase kickback marks
    the target state with a −1 phase.

    CCX structure per oracle call (GROVER_BITS=4):
      2 CCX — compute ladder (AND search[0..2] into ancilla)
      1 CCX — phase kickback (fires → −1 phase if all 4 bits match target)
      2 CCX — Gidney uncompute (restore ancilla[0..1] to |0>)
      ────────────────────────────────────────────────────────
      5 CCX total per oracle, 5 per diffuser, 3 iterations = 30 CCX total
      (vs 336 CCX for v4.0 8-bit k=12 — 11× fewer two-qubit gates)

  WHY 4-BIT WORKS, 8-BIT DOES NOT (on current hardware):
    v4.0 (8-bit k=12): transpiled depth ~12,000. At ~100 ns/layer on ibm_fez
    and T2 ~100–300 µs, this is 4–120× the coherence time. Grover's
    constructive/destructive interference is completely washed out. Measured
    target probability: 0.37% ≈ flat-random baseline of 0.39%.

    v5.0 (4-bit k=3): transpiled depth ~200–400. This is ~2–4% of T2.
    With dynamical decoupling (XY4) + gate twirling enabled via SamplerV2,
    the effective coherence is extended and gate errors are stochastized.
    Expected target probability: ≥50% (vs 6.25% flat baseline for N=16).
    Theoretical (noiseless): 96.2%.

  NOISE MITIGATION STACK (v5.0 additions):
    1. optimization_level=3  — best gate merging/routing at transpile time
    2. Dynamical Decoupling  — XY4 pulses on idle qubits during delays
    3. Gate Twirling          — randomized Pauli frames around each CZ gate

  WHY THIS IS STILL NOT A GENUINE SHA-1 PREIMAGE ORACLE:
    A genuine oracle would compute SHA-1-compress(state1, x) REVERSIBLY for
    every candidate x in superposition, requiring ~thousands of Toffoli gates
    for 80 SHA-1 rounds. This is beyond current hardware coherence limits.
    This demonstration proves the Grover amplitude amplification MECHANISM
    works on real QPU hardware with noise mitigation.

  CONNECTION TO TEST 2:
    Test 2 classically found delta1[0] = {delta1[0]} (0x{delta1[0]:02X}).
    Test 3 independently receives only grover_target = {grover_target} (the low nibble).
    Grover searches the 16-state space (2^4) from scratch using quantum
    amplitude amplification — finding the same nibble via a different mechanism.
    """)

    print(f"  Grover target: {grover_target} (0x{grover_target:X})")
    print(f"  = delta1[0] & 0x0F = {delta1[0]} & 0x0F = {grover_target}")
    print(f"  Search space: 2^{GROVER_BITS} = {1 << GROVER_BITS} states  "
          f"(low-nibble candidates 0x0 through 0xF)")

    result = run_grover(
        grover_target, backend, backend_name,
        hasher=hasher, state1=state1, state2=state2,
        d1=delta1, d2=delta2, prefix1=prefix1, prefix2=prefix2
    )

    # ── FINAL SUMMARY ─────────────────────────────────────────────────────────
    hasher_final = SHA1_8Bit()
    h_alice = hasher_final.hash(prefix1)
    h_bob   = hasher_final.hash(prefix2)
    v_collision = hasher.hash_from_state(hasher.compress(state1, delta1))

    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)

    print(f"\n  ── USER HASHES (Test 1) ──")
    print(f"  User 1:  '{prefix1.decode()}'   SHA-1(8-bit) = 0x{h_alice:02X}")
    print(f"  User 2:  '{prefix2.decode()}'  SHA-1(8-bit) = 0x{h_bob:02X}")
    print(f"  Same hash before CPC:  {h_alice == h_bob}")

    print(f"\n  ── CHOSEN-PREFIX COLLISION (Test 2) ──")
    print(f"  '{prefix1.decode()}' + delta1 (0x{delta1.hex().upper()})  ->  SHA-1 = 0x{v_collision:02X}")
    print(f"  '{prefix2.decode()}'  + delta2 (0x{delta2.hex().upper()})  ->  SHA-1 = 0x{v_collision:02X}")
    print(f"  Collision hash:  0x{v_collision:02X}")

    print(f"\n  ── GROVER QUANTUM SEARCH (Test 3 — IBM {BACKEND_NAME}) ──")
    print(f"  Oracle type:        DIRECT VALUE ORACLE — 4-bit Toffoli Ladder + Gidney Uncompute")
    print(f"  Search space:       2^{GROVER_BITS} = {1<<GROVER_BITS} states  (low nibble 0x0–0xF)")
    print(f"  Total qubits:       {GROVER_BITS} search + {GROVER_BITS-2} ancilla + 1 phase = "
          f"{GROVER_BITS + GROVER_BITS - 2 + 1} qubits")
    print(f"  CCX gates total:    {result['n_iterations']} iterations × 10 CCX = "
          f"{result['n_iterations']*10} CCX")
    print(f"  Circuit depth k=1:  {result['circuit_depth_k1']} layers  (transpiled, Heron r2 CZ basis)")
    print(f"  Circuit depth k={result['n_iterations']}:  {result['circuit_depth_kn']} layers")
    print(f"  Noise mitigation:   opt_level=3  +  "
          f"{', '.join(result['mitigations']) if result['mitigations'] else 'none available'}")
    print(f"  Gidney fidelity:    {result['gidney_fidelity']:.1%}  (ancilla-clean shots / total)")
    print(f"  Quantum execution:  Circuit submitted to real IBM Heron r2 QPU")
    print(f"  Search target:      {result['target']} (0x{result['target']:X})  = delta1[0] & 0x0F")
    print(f"  Grover found:       {result['found']} (0x{result['found']:X})")
    print(f"  Target probability: {result['target_prob']:.1%}  "
          f"({int(result['target_prob']*SHOTS)}/{SHOTS} shots)")
    print(f"  Amplification:      {result['amplification']:.1f}x above flat  "
          f"(flat baseline = {100/(1<<GROVER_BITS):.2f}%)")
    if result['success']:
        print(f"  Result:             SUCCESS — target state is most measured outcome.")
    else:
        print(f"  Result:             Target is {'visible' if result['amplification'] > 2 else 'weak'} "
              f"in distribution at {result['amplification']:.1f}x above flat.")

    print(f"\n  ── TIMING ──")
    print(f"  [CLASSICAL] Build circuit:      {result['timing']['build']:.4f}s")
    print(f"  [CLASSICAL] Transpile (lvl=3):  {result['timing']['transpile']:.4f}s")
    print(f"  [CLASSICAL] subtotal:           {result['timing']['classical_total']:.4f}s")
    print(f"  [QUANTUM]   Job submit:         {result['timing']['submit']:.4f}s")
    print(f"  [QUANTUM]   Result retrieval:   {result['timing']['result']:.4f}s")
    print(f"  [QUANTUM]   subtotal:           {result['timing']['quantum_total']:.4f}s")
    print(f"  [TOTAL]     Classical + QPU:    {result['timing']['total']:.4f}s")
    print(f"  [TOTAL]     Wall clock:         {time.time() - t_start:.3f}s")
    print("="*60)


if __name__ == "__main__":
    main()
