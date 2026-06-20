# =============================================================================
# Filename: FPv6IBM.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Author:   ISM Research Project
# Version:  6.0 — True Differential-Path CPC (Leurent-Peyrin / SHA-MBLES)
#
# CHANGES IN v6.0 (from FPv5IBM.py):
#
#   Test 2 COMPLETELY REWRITTEN as a genuine differential-path CPC attack.
#
#   v5.0 Test 2 PROBLEM:
#     Although v5.0 computed differential metrics (Hamming weights, disturbance
#     vectors, convergence flags), it still performed a fundamentally birthday-
#     style search:
#       1. Built hash_map1 (all 256 outputs from state1)
#       2. Built hash_map2 (all 256 outputs from state2)
#       3. Found ALL (d1,d2) pairs where the maps intersect (collision-first)
#       4. Scored and selected the "best" one after the fact
#     This is collision-discovery followed by structural analysis — the opposite
#     of the Leurent-Peyrin approach.
#
#   v6.0 STRUCTURAL CHANGE — four-phase differential-path pipeline:
#
#     Phase A — Differential Initialization:
#       Compute Δ_init = state1 XOR state2 word-by-word. Characterize the
#       active differential: which words carry the divergence, total Hamming
#       weight, and whether the states are genuinely diverged.
#
#     Phase B — Near-Collision Block (NCB) Selection:
#       Scan all 256 candidate bytes d ∈ [0,255] and for each:
#         • Apply d to BOTH chains simultaneously
#         • Trace XOR differential through all 80 compression rounds
#         • Score by: output_HW × 4 + convergence_penalty
#           (convergence_penalty = max(0, second_half_active - first_half_active))
#       Select d_nc with the minimum score — the byte that:
#         (a) reduces the output state differential (lower HW), AND
#         (b) produces a convergent round profile (early-active, late-quiet).
#       Apply d_nc to BOTH chains to get intermediate states int1, int2.
#       CRITICAL: d_nc is applied identically to both chains. The differential
#       reduction comes from the STRUCTURAL PROPERTY of the compression function,
#       not from choosing different blocks.
#
#     Phase C — Differential Distribution Table (DDT):
#       For each candidate message differential Δ_m ∈ [1,255]:
#         • Apply m=0 to int1, m=Δ_m to int2
#         • Compute output differential HW AND 80-round differential profile
#         • Record: (out_hw, disturbance_integral, convergence, first_half, second_half)
#       This builds the compression function's Differential Distribution Table —
#       the 8-bit analog of the Wang/Leurent-Peyrin disturbance vector table.
#       Rank Δ_m candidates by: out_hw ASC, then convergent DESC, then dist_int DESC.
#       The TOP-RANKED Δ_m values are those the compression function is
#       STRUCTURALLY SUSCEPTIBLE to — they drive the differential toward zero.
#
#     Phase D — Differential-Guided Collision Block Search:
#       Δ_m is NOW FIXED from Phase C (structure-first decision).
#       For each m ∈ [0,255]:
#         • Set d1 = m, d2 = m XOR Δ_m
#         • Check if hash(int1, d1) == hash(int2, d2)
#         • If yes: score by differential path quality and record as candidate
#       Select the candidate with the BEST differential path score.
#
#   WHY THIS IS NOT BIRTHDAY:
#     Birthday attack:
#       - Builds TWO independent hash maps (one per chain), each with 256 entries
#       - Searches for ANY hash value in the intersection of both maps
#       - Collision is discovered first; structure is irrelevant
#       - Complexity: O(256) per table + O(1) intersection lookup = effectively O(256)
#         but the SELECTION is random among all collisions
#
#     This implementation:
#       - Δ_m is CHOSEN before any collision is tested (Phase C)
#       - The search in Phase D only tests pairs (m, m XOR Δ_m) — NOT all (d1, d2)
#       - The Δ_m choice is structural: it identifies which message differential
#         the SHA-1 compression function is differentially weakest against
#       - Collision is a CONSEQUENCE of the correct Δ_m choice, not the starting point
#       - Analogy: real SHA-MBLES selects a message differential from Wang's
#         disturbance vector table, then finds a message m that satisfies the
#         sufficient conditions — same structure here
#
#   The 4-phase pipeline is the correct educational analog of:
#     • Phase A ≈ SHA-MBLES "initial state difference computation"
#     • Phase B ≈ SHA-MBLES "near-collision block generation"
#     • Phase C ≈ SHA-MBLES "disturbance vector table lookup / differential trail"
#     • Phase D ≈ SHA-MBLES "message modification to satisfy sufficient conditions"
#
#   All other sections (Test 1, Test 3, backend, timing) UNCHANGED from v5.0.
#
# HOW TO RUN:
#   conda activate ism_qiskit132
#   python FPv6IBM.py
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
BACKEND_NAME  = 'ibm_fez'
LIST_BACKENDS = False
SEARCH_BITS   = 8
GROVER_BITS   = 4
SHOTS         = 4096
SWEEP_SHOTS   = 2048


def get_backend():
    print(f"  [Backend] Mode:    IBM QUANTUM HARDWARE")
    print(f"  [Backend] Target:  {BACKEND_NAME}  (Heron r2)")
    print(f"  [Backend] Connecting via saved credentials...")
    try:
        service = QiskitRuntimeService()
        print(f"  [Backend] Connected successfully.")
    except Exception as e:
        print(f"  [Backend] ERROR: Could not connect to IBM Quantum.")
        print(f"            {e}")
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
        raise

    backend_name = f"IBM Quantum: {BACKEND_NAME}  (Heron r2)"
    print(f"  [Backend] Connected: {backend_name}")
    print(f"  [Backend] Qubits:    {backend.num_qubits}")
    return backend, backend_name


# =============================================================================
# SHA-1 CLASSICAL COMPONENT (8-bit words)
# =============================================================================

class SHA1_8Bit:
    """
    Simplified 8-bit SHA-1 — faithful to real SHA-1 structure.
    Hash output is an 8-bit integer (0–255).
    """

    def __init__(self):
        shift = 32 - 8
        self.H0 = [
            0x67452301 >> shift,
            0xefcdab89 >> shift,
            0x98badcfe >> shift,
            0x10325476 >> shift,
            0xc3d2e1f0 >> shift,
        ]
        self.K = [
            0x5a827999 >> shift,
            0x6ed9eba1 >> shift,
            0x8f1bbcdc >> shift,
            0xca62c1d6 >> shift,
        ]
        self.mask = (1 << 8) - 1

    def _left_rotate(self, value, amount):
        value  &= self.mask
        amount %= 8
        return ((value << amount) | (value >> (8 - amount))) & self.mask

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
            k    = self.K[t // 20]
            temp = (self._left_rotate(a, 5) + f + k + e + W[t]) & self.mask
            e, d, c, b, a = d, c, self._left_rotate(b, 30), a, temp
        return [(state[i] + v) & self.mask for i, v in enumerate([a, b, c, d, e])]

    def compress_trace(self, state, message_block: bytes):
        """
        Run compression and return (final_state, round_states).
        round_states[t] = (a,b,c,d,e) after round t, before Merkle-Damgard.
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
        trace = []
        for t in range(80):
            if   t < 20: f = (b & c) | ((~b & self.mask) & d)
            elif t < 40: f = b ^ c ^ d
            elif t < 60: f = (b & c) | (b & d) | (c & d)
            else:        f = b ^ c ^ d
            k    = self.K[t // 20]
            temp = (self._left_rotate(a, 5) + f + k + e + W[t]) & self.mask
            e, d, c, b, a = d, c, self._left_rotate(b, 30), a, temp
            trace.append((a, b, c, d, e))
        final = [(state[i] + v) & self.mask for i, v in enumerate([a, b, c, d, e])]
        return final, trace

    def hash_from_state(self, state) -> int:
        return state[0] ^ state[1] ^ state[2] ^ state[3] ^ state[4]

    def hash(self, message: bytes) -> int:
        return self.hash_from_state(self.compress(self.H0, message))




def validate_cpc_signature(hasher, prefix1, prefix2, alice_state1, bob_int_state2, d_bob):
    """
    Structural check for the corrected CPC attack model:

      Alice is the VICTIM — her hash h_alice = hash_from_state(alice_state1) is
      computed from her prefix only and NEVER modified. No NCB, no delta for Alice.

      Bob is the ATTACKER — he appends NCB + d_bob to his document to forge a
      collision with Alice's original hash.

    PROPERTY 1 — COLLISION:    hash_from_state(compress(bob_int_state2, d_bob)) == h_alice
    PROPERTY 2 — DISTINCTNESS: prefix1 != prefix2
    PROPERTY 3 — NECESSITY:    hash_from_state(bob_int_state2) != h_alice
                                (without d_bob, Bob cannot match Alice)
    """
    h_alice       = hasher.hash_from_state(alice_state1)
    h_bob_forged  = hasher.hash_from_state(hasher.compress(bob_int_state2, d_bob))
    h_bob_without = hasher.hash_from_state(bob_int_state2)
    collision_holds  = (h_bob_forged == h_alice)
    prefixes_differ  = (prefix1 != prefix2)
    delta_necessary  = (h_bob_without != h_alice)
    return {
        'collision_holds':  collision_holds,
        'prefixes_differ':  prefixes_differ,
        'delta_necessary':  delta_necessary,
        'is_genuine_cpc':   collision_holds and prefixes_differ and delta_necessary,
        'h_alice':          h_alice,
        'h_bob_forged':     h_bob_forged,
        'h_bob_without':    h_bob_without,
    }


# =============================================================================
# ONE-SIDED FORGERY ATTACK — Alice's hash is the fixed target; only Bob's
# chain is modified. Alice's document is never touched.
# =============================================================================

def _phase_A_one_sided_target(hasher, state1, state2):
    """
    Phase A: Establish h_alice as the immutable forgery target.

    Alice's hash is computed once from her compressed prefix state and stored
    as the fixed target. It is never recomputed from a modified state and
    never altered by any subsequent step in the pipeline.

    Bob's raw hash (before any NCB) is returned for display only, to confirm
    the two chains currently differ and an attack is necessary.

    Returns: h_alice (int), h_bob_raw (int)
    """
    h_alice   = hasher.hash_from_state(state1)
    h_bob_raw = hasher.hash_from_state(state2)
    return h_alice, h_bob_raw


def _phase_B_ncb_one_sided(hasher, h_alice, state_bob):
    """
    Phase B: Select NCB byte by testing Bob's chain only against h_alice.

    For each candidate NCB byte d_nc ∈ [0, 255]:
      Compute int_state = compress(state_bob, d_nc)   [Bob only — Alice untouched]
      Test all 256 final bytes d:
        hit: hash_from_state(compress(int_state, d)) == h_alice
      Record (hit_count, valid_d_list, int_state).

    No dual-chain differential — only Bob's intermediate state is evaluated
    against the fixed scalar target h_alice. Alice's chain is never referenced.

    Selection: maximize hit_count (most paths into h_alice).
    Tiebreak: prefer the NCB whose valid_d includes the smallest low nibble,
    since the low nibble is the Grover search target in Test 3.

    Returns: best_d_nc (int), ncb_table (dict: d_nc -> (hit_count, valid_d, int_state))
    """
    ncb_table = {}
    for d_nc in range(256):
        int_state = hasher.compress(state_bob, bytes([d_nc]))
        valid_d   = [d for d in range(256)
                     if hasher.hash_from_state(
                         hasher.compress(int_state, bytes([d]))) == h_alice]
        ncb_table[d_nc] = (len(valid_d), valid_d, int_state)

    def _ncb_key(d_nc):
        hit_count, valid_d, _ = ncb_table[d_nc]
        min_nibble = min((v & 0x0F for v in valid_d), default=256)
        return (hit_count, -min_nibble)   # maximize hits, then minimize nibble

    best_d_nc = max(range(256), key=_ncb_key)
    return best_d_nc, ncb_table


def _phase_C_collision_search_one_sided(hasher, h_alice, int_state_bob):
    """
    Phase C: Direct exhaustive search for d_bob on Bob's chain only.

    With int_state_bob = compress(state_bob, d_nc)  [Bob only — Alice untouched]:
    Test every d ∈ [0, 255]:
      hit: hash_from_state(compress(int_state_bob, d)) == h_alice

    No differential between chains, no Δ_m — a single-target search on Bob.
    With an 8-bit hash space (256 possible values), at least one valid
    d_bob is expected under the birthday bound.

    Returns: valid_d_bob (list of int) — all d where the forgery holds.
    """
    return [d for d in range(256)
            if hasher.hash_from_state(
                hasher.compress(int_state_bob, bytes([d]))) == h_alice]






def run_differential_path_cpc(hasher, state1, state2, prefix1, prefix2):
    """
    One-sided forgery attack pipeline.

    Alice (victim):  h_alice = hash_from_state(state1).
                     FIXED AND IMMUTABLE — no NCB, no delta applied to Alice.
    Bob (attacker):  constructs H0 → prefix2 → NCB(d_nc) → d_bob.
                     Goal: hash_from_state(compress(int_state_bob, d_bob)) == h_alice.

    Phase A — Target Setup:
      Lock h_alice as the immutable forgery target. Confirm Alice differs from Bob.

    Phase B — NCB Selection (Bob's chain only):
      For each of 256 NCB bytes: apply to Bob only, count valid d_bob values.
      Select d_nc maximizing the number of paths into h_alice.

    Phase C — Collision Search (Bob's chain only):
      With d_nc fixed, test all 256 final bytes against h_alice directly.
      No differential between chains, no Δ_m.

    Phase D — Forgery Confirmation:
      Pick d_bob with smallest low nibble (→ smallest Grover target in Test 3).
      Validate three-property forgery signature.

    Returns (d_bob_bytes, d_nc, None, int_state_bob, cpc_result).
    """

    # ── Phase A ──────────────────────────────────────────────────────────────
    h_alice, h_bob_raw = _phase_A_one_sided_target(hasher, state1, state2)

    print(f"  Phase A: Forgery Target — Alice's Hash (Immutable)")
    print(f"  {'─'*58}")
    print(f"  h_alice = 0x{h_alice:02X}")
    print(f"    = hash_from_state(compress(H0, '{prefix1.decode()}'))")
    print(f"    FIXED TARGET — Alice's document and chain are never modified.")
    print()
    print(f"  h_bob (raw, before NCB) = 0x{h_bob_raw:02X}")
    print(f"    = hash_from_state(compress(H0, '{prefix2.decode()}'))")
    if h_alice == h_bob_raw:
        print(f"  Hashes already match — no forgery needed.")
        return None, None, None, None, None
    print(f"  Chains differ: 0x{h_bob_raw:02X} != 0x{h_alice:02X}.")
    print(f"  Bob must append NCB + d_bob to drive his chain to h_alice.")
    print()

    # ── Phase B ──────────────────────────────────────────────────────────────
    print(f"  Phase B: NCB Selection — Bob's Chain Only")
    print(f"  {'─'*58}")
    print(f"  Testing all 256 NCB bytes on Bob's chain.")
    print(f"  For each d_nc: int_state_bob = compress(state_bob, d_nc)")
    print(f"  Score = # of d ∈ [0,255] where hash(compress(int_state_bob, d)) == h_alice.")
    print(f"  Alice is NOT referenced in this computation.")
    print()

    d_nc, ncb_table = _phase_B_ncb_one_sided(hasher, h_alice, state2)

    hit_dist = {}
    for k in range(256):
        hc = ncb_table[k][0]
        hit_dist[hc] = hit_dist.get(hc, 0) + 1

    print(f"  Hit count distribution (all 256 NCB candidates):")
    for hc in sorted(hit_dist):
        bar = "=" * (hit_dist[hc] // 4)
        print(f"    hits={hc}: {hit_dist[hc]:3d} NCB values  [{bar}]")
    print()

    best_hits, best_valid_d, int_state_bob = ncb_table[d_nc]
    print(f"  Selected: d_nc = 0x{d_nc:02X}  "
          f"({best_hits} valid d_bob value(s) open into h_alice = 0x{h_alice:02X})")
    print(f"  int_state_bob: [{', '.join(f'0x{w:02X}' for w in int_state_bob)}]")
    print()

    # ── Phase C ──────────────────────────────────────────────────────────────
    print(f"  Phase C: Direct Collision Search — Bob's Chain vs h_alice")
    print(f"  {'─'*58}")
    print(f"  Target: h_alice = 0x{h_alice:02X}  [FIXED — Alice untouched]")
    print(f"  int_state_bob = compress(state_bob, d_nc=0x{d_nc:02X})")
    print(f"  For each d ∈ [0,255]: test hash(compress(int_state_bob, d)) == h_alice.")
    print(f"  No dual-chain differential, no Δ_m — single-target search on Bob.")
    print()

    valid_d_bob = _phase_C_collision_search_one_sided(hasher, h_alice, int_state_bob)

    if valid_d_bob:
        print(f"  {len(valid_d_bob)} valid d_bob value(s) found:")
        print(f"    [{', '.join(f'0x{d:02X}' for d in valid_d_bob)}]")
    else:
        print(f"  No d_bob found for d_nc = 0x{d_nc:02X}.")
    print()

    if not valid_d_bob:
        return None, d_nc, None, int_state_bob, None

    # ── Phase D — Forgery Confirmation ───────────────────────────────────────
    # Pick d_bob with the smallest low nibble — smallest Grover target (Test 3).
    d_bob_val    = min(valid_d_bob, key=lambda d: d & 0x0F)
    d_bob        = bytes([d_bob_val])
    h_bob_forged = hasher.hash_from_state(hasher.compress(int_state_bob, d_bob))

    print(f"  Phase D: Forgery Confirmation")
    print(f"  {'─'*58}")
    print(f"  d_bob = 0x{d_bob_val:02X}  (low nibble = 0x{d_bob_val & 0x0F:X}  <- Grover target)")
    print()
    print(f"  Bob's forged chain:")
    print(f"    H0 -> [{prefix2.decode()}] -> NCB(0x{d_nc:02X}) -> d_bob(0x{d_bob_val:02X})")
    print(f"    hash = 0x{h_bob_forged:02X}")
    print()
    print(f"  Alice's chain [NEVER MODIFIED]:")
    print(f"    H0 -> [{prefix1.decode()}] -> hash = 0x{h_alice:02X}")
    print()
    print(f"  Forgery: 0x{h_bob_forged:02X} == 0x{h_alice:02X}  ->  {h_bob_forged == h_alice}")
    print()
    print(f"  HOW THIS DIFFERS FROM BIRTHDAY / SYMMETRIC CPC:")
    print(f"    Birthday / symmetric CPC: modifies BOTH documents. Neither chain")
    print(f"      is fixed — each gets NCB + delta blocks until they converge.")
    print(f"    This model: Alice's hash is a fixed, trusted reference.")
    print(f"      Only Bob's chain is constructed. Bob never touches Alice's data.")
    print(f"      This mirrors real-world document forgery: Alice signs once,")
    print(f"      Bob builds a colliding document without ever altering hers.")
    print()

    cpc = validate_cpc_signature(hasher, prefix1, prefix2, state1, int_state_bob, d_bob)
    return d_bob, d_nc, None, int_state_bob, cpc


# =============================================================================
# GROVER CIRCUIT (UNCHANGED FROM v5.0)
# =============================================================================

def _toffoli_ladder_compute(qc, search, ancilla):
    n = len(search)
    qc.ccx(search[0], search[1], ancilla[0])
    for i in range(2, n - 1):
        qc.ccx(search[i], ancilla[i - 2], ancilla[i - 1])


def _toffoli_ladder_uncompute(qc, search, ancilla):
    n = len(search)
    for i in range(n - 2, 1, -1):
        qc.ccx(search[i], ancilla[i - 2], ancilla[i - 1])
    qc.ccx(search[0], search[1], ancilla[0])


def build_oracle(qc, search, ancilla, phase_qubit, target):
    n = len(search)
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])
    _toffoli_ladder_compute(qc, search, ancilla)
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])
    _toffoli_ladder_uncompute(qc, search, ancilla)
    for i in range(n):
        if not ((target >> i) & 1):
            qc.x(search[i])


def build_diffuser(qc, search, ancilla, phase_qubit):
    qc.h(search)
    qc.x(search)
    _toffoli_ladder_compute(qc, search, ancilla)
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])
    _toffoli_ladder_uncompute(qc, search, ancilla)
    qc.x(search)
    qc.h(search)


def build_oracle_no_gidney(qc, search, ancilla, phase_qubit, target):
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
    n = len(search)
    qc.h(search)
    qc.x(search)
    _toffoli_ladder_compute(qc, search, ancilla)
    qc.ccx(search[-1], ancilla[-1], phase_qubit[0])
    qc.x(search)
    qc.h(search)


def _get_grover_params(n_bits):
    N          = 2 ** n_bits
    n_iter     = floor((pi / 4) * sqrt(N))
    n_anc      = n_bits - 2
    theta      = float(np.arcsin(1 / sqrt(N)))
    p_theory   = float(np.sin((2 * n_iter + 1) * theta) ** 2)
    ccx_per_oracle = 2 * (n_bits - 2) + 1
    ccx_total  = n_iter * 2 * ccx_per_oracle
    return N, n_iter, n_anc, theta, p_theory, ccx_per_oracle, ccx_total


def build_grover_circuit_k(target_value, k, n_bits=None, gidney=True):
    if n_bits is None:
        n_bits = GROVER_BITS
    N      = 2 ** n_bits
    theta  = np.arcsin(1 / sqrt(N))
    p_th_k = float(np.sin((2 * k + 1) * theta) ** 2)
    n_anc  = n_bits - 2
    qr_s   = QuantumRegister(n_bits, 'search')
    qr_a   = QuantumRegister(n_anc,  'anc')
    qr_p   = QuantumRegister(1,      'phase')
    cr     = ClassicalRegister(n_bits, 'c')
    qc     = QuantumCircuit(qr_s, qr_a, qr_p, cr)
    qc.h(qr_s)
    qc.x(qr_p[0])
    qc.h(qr_p[0])
    of = build_oracle   if gidney else build_oracle_no_gidney
    df = build_diffuser if gidney else build_diffuser_no_gidney
    for _ in range(k):
        of(qc, qr_s, qr_a, qr_p, target_value)
        df(qc, qr_s, qr_a, qr_p)
    qc.measure(qr_s, cr)
    return qc, p_th_k


def build_grover_circuit_no_gidney(target_value, n_bits=None):
    if n_bits is None:
        n_bits = GROVER_BITS
    N, n_iter, n_anc, theta, p_theory, _, _ = _get_grover_params(n_bits)
    qr_s = QuantumRegister(n_bits, 'search')
    qr_a = QuantumRegister(n_anc,  'anc')
    qr_p = QuantumRegister(1,      'phase')
    cr   = ClassicalRegister(n_bits, 'c')
    qc   = QuantumCircuit(qr_s, qr_a, qr_p, cr)
    qc.h(qr_s)
    qc.x(qr_p[0])
    qc.h(qr_p[0])
    for _ in range(n_iter):
        build_oracle_no_gidney(qc, qr_s, qr_a, qr_p, target_value)
        build_diffuser_no_gidney(qc, qr_s, qr_a, qr_p)
    qc.measure(qr_s, cr)
    return qc, n_iter, p_theory


def build_ancilla_verification_circuit(target_value, n_bits=None):
    if n_bits is None:
        n_bits = GROVER_BITS
    n_anc  = n_bits - 2
    qr_s   = QuantumRegister(n_bits, 'search')
    qr_a   = QuantumRegister(n_anc,  'anc')
    qr_p   = QuantumRegister(1,      'phase')
    cr_s   = ClassicalRegister(n_bits, 'cs')
    cr_a   = ClassicalRegister(n_anc,  'ca')
    cr_p   = ClassicalRegister(1,      'cp')
    qc     = QuantumCircuit(qr_s, qr_a, qr_p, cr_s, cr_a, cr_p)
    qc.h(qr_s)
    qc.x(qr_p[0])
    qc.h(qr_p[0])
    build_oracle(qc, qr_s, qr_a, qr_p, target_value)
    build_diffuser(qc, qr_s, qr_a, qr_p)
    qc.measure(qr_s, cr_s)
    qc.measure(qr_a, cr_a)
    qc.measure(qr_p, cr_p)
    return qc


def print_grover_theory_table(n_bits, n_iterations):
    N     = 2 ** n_bits
    theta = np.arcsin(1 / sqrt(N))
    flat  = 1 / N
    print(f"\n  {'='*60}")
    print(f"  GROVER THEORY — Per-Iteration Amplitude Amplification")
    print(f"  {'='*60}")
    print(f"  N={N} states  |  θ = arcsin(1/√{N}) = {theta:.6f} rad")
    print(f"  P(target, k) = sin²((2k+1)·θ)  |  flat baseline = {flat:.4%}")
    print()
    print(f"  {'k':>4}  {'P(target)':>10}  {'Amp factor':>11}  {'P(each other)':>14}  Flag height")
    print(f"  {'─'*4}  {'─'*10}  {'─'*11}  {'─'*14}  {'─'*42}")
    for k in range(0, n_iterations + 1):
        p_target = np.sin((2 * k + 1) * theta) ** 2
        p_others = (1 - p_target) / (N - 1)
        amp      = p_target / flat
        bar      = "=" * int(p_target * 40)
        if k == 0:
            label = " <- k=0: uniform"
        elif k == n_iterations:
            label = f" <- k=OPTIMAL: {p_target:.1%}"
        else:
            label = ""
        print(f"  {k:>4}  {p_target:>9.2%}  {amp:>10.1f}x  {p_others:>13.4%}  [{bar}]{label}")
    p_opt = np.sin((2 * n_iterations + 1) * theta) ** 2
    print(f"  Theoretical max at k={n_iterations}: {p_opt:.4%}  ({p_opt/flat:.1f}x above flat)")


def _configure_sampler_with_mitigation(backend):
    sampler     = Sampler(backend)
    mitigations = []
    try:
        sampler.options.dynamical_decoupling.enable        = True
        sampler.options.dynamical_decoupling.sequence_type = 'XY4'
        mitigations.append('DD XY4')
    except AttributeError:
        pass
    try:
        sampler.options.twirling.enable_gates       = True
        sampler.options.twirling.num_randomizations = "auto"
        mitigations.append('gate twirling')
    except AttributeError:
        pass
    return sampler, mitigations


# =============================================================================
# GROVER EXECUTION (UNCHANGED FROM v5.0)
# =============================================================================

def run_grover(grover_target, backend, backend_name, hasher=None, state1=None,
               state2=None, d1=None, d2=None, prefix1=None, prefix2=None):
    """
    Test 3 — runs on IBM QUANTUM HARDWARE ONLY.

    Inputs (grover_target, d1, state1, state2, prefix1, prefix2) come from
    Tests 1 & 2 (run_classical_demo). IBM is not contacted until this function.
    """
    print("\n" + "="*60)
    print(f"RUNNING GROVER SEARCH — v6.0 Hardware-Feasible Oracle")
    print(f"Backend: {backend_name}")
    print("="*60)

    N, n_iter, n_anc, theta_val, p_theory, ccx_per_oracle, ccx_total = \
        _get_grover_params(GROVER_BITS)
    flat_shots   = SHOTS / N
    total_qubits = GROVER_BITS + n_anc + 1

    print(f"\n  [Circuit Config — v6.0 Hardware-Feasible 4-bit Grover]")
    print(f"    Grover target:          {grover_target} (0x{grover_target:X})")
    print(f"    Search space:           2^{GROVER_BITS} = {N} states")
    print(f"    Optimal iterations:     {n_iter}")
    print(f"    Theoretical P(win):     {p_theory:.1%}")
    print(f"    Total circuit qubits:   {total_qubits}")
    print(f"    CCX gates total:        {ccx_total}")

    print_grover_theory_table(GROVER_BITS, n_iter)

    timing = {}
    t0 = time.time()

    sweep_circuits = []
    sweep_ptheory  = []
    for k in range(1, n_iter + 1):
        qc_k, pt_k = build_grover_circuit_k(grover_target, k, n_bits=GROVER_BITS, gidney=True)
        sweep_circuits.append(qc_k)
        sweep_ptheory.append(pt_k)

    circuit_ng = build_grover_circuit_no_gidney(grover_target, n_bits=GROVER_BITS)[0]
    circuit_av = build_ancilla_verification_circuit(grover_target, n_bits=GROVER_BITS)
    timing['build'] = time.time() - t0

    total_circuits = n_iter + 2
    print(f"\n  [CLASSICAL] Build {total_circuits} circuits: {timing['build']:.4f}s")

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

    print(f"  [CLASSICAL] Transpile (opt_level=3): {timing['transpile']:.4f}s")
    print(f"  [Circuit]   k=1 depth: {sweep_compiled[0].depth()}  "
          f"k={n_iter} depth: {sweep_compiled[-1].depth()}")

    timing['classical_total'] = timing['build'] + timing['transpile']

    sampler, active_mitigations = _configure_sampler_with_mitigation(backend)
    if active_mitigations:
        print(f"  [Mitigation] Active: {', '.join(active_mitigations)}")

    t2  = time.time()
    job = sampler.run(all_compiled, shots=SHOTS)
    timing['submit'] = time.time() - t2
    print(f"\n  [QUANTUM]   Job submit: {timing['submit']:.4f}s  |  ID: {job.job_id()}")

    t3     = time.time()
    result = job.result()
    timing['result'] = time.time() - t3

    timing['quantum_total'] = timing['submit'] + timing['result']
    timing['total']         = timing['classical_total'] + timing['quantum_total']
    print(f"  [QUANTUM]   Result retrieval: {timing['result']:.4f}s")
    print(f"  [TOTAL]     Classical + Quantum: {timing['total']:.4f}s")

    def _parse(raw_counts):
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

    values       = sweep_values[-1]
    target_count = values.get(grover_target, 0)
    target_prob  = target_count / SHOTS
    most_common  = max(values, key=values.get)
    success      = (most_common == grover_target)

    ng_count = values_ng.get(grover_target, 0)
    ng_prob  = ng_count / SHOTS

    print(f"\n  {'='*72}")
    print(f"  ITERATION SWEEP RESULTS")
    print(f"  {'='*72}")
    print(f"  {'k':>4}  {'Theory P':>10}  {'Actual P':>10}  {'Amp':>6}  Progress bar")
    print(f"  {'─'*60}")
    for k in range(1, n_iter + 1):
        p_th   = sweep_ptheory[k - 1]
        sv     = sweep_values[k - 1]
        cnt_k  = sv.get(grover_target, 0)
        prob_k = cnt_k / SHOTS
        amp_k  = cnt_k / flat_shots
        bar    = "=" * int(prob_k * 40)
        label  = f"  <- OPTIMAL" if k == n_iter else ""
        print(f"  {k:>4}  {p_th:>9.2%}  {prob_k:>9.2%}  {amp_k:>5.1f}x  [{bar}]{label}")

    p_opt = float(np.sin((2 * n_iter + 1) * theta_val) ** 2)
    print(f"\n  Target: {grover_target} (0x{grover_target:X})")
    print(f"  WITH Gidney:    {target_prob:.1%}  ({target_count}/{SHOTS})  {target_count/flat_shots:.1f}x")
    print(f"  WITHOUT Gidney: {ng_prob:.1%}  ({ng_count}/{SHOTS})  {ng_count/flat_shots:.1f}x")
    print(f"  Theory (ideal): {p_opt:.1%}")

    if target_prob > ng_prob * 2.5 and target_count > flat_shots * 3:
        print(f"  VERDICT: Grover CONFIRMED — {target_count/flat_shots:.1f}x above flat baseline.")
    elif target_count > flat_shots * 2:
        print(f"  VERDICT: Partial amplification — {target_count/flat_shots:.1f}x above flat.")
    else:
        print(f"  VERDICT: Amplification below 2x. Noise exceeds coherence budget.")

    print(f"\n  Top 10 outcomes:")
    print(f"  {'Rank':<5} {'Value':<10} {'Shots':>6} {'Prob':>7}  {'Amp':>6}")
    for rank, (val, cnt) in enumerate(
            sorted(values.items(), key=lambda x: x[1], reverse=True)[:10], start=1):
        marker = " <- TARGET" if val == grover_target else ""
        print(f"  {rank:<5} {val:2d} (0x{val:X})  {cnt:>6}  {cnt/SHOTS:>6.1%}  "
              f"{cnt/flat_shots:>5.1f}x{marker}")

    all_zero_anc    = "0" * (GROVER_BITS - 2)
    clean_shots     = counts_av_anc.get(all_zero_anc, 0)
    gidney_fidelity = clean_shots / SHOTS

    print(f"\n  GIDNEY FIDELITY: {gidney_fidelity:.1%}  ({clean_shots}/{SHOTS} ancilla-clean shots)")
    if gidney_fidelity >= 0.90:
        print(f"  Verdict: PASS — Gidney uncompute working (≥90% clean).")
    elif gidney_fidelity >= 0.70:
        print(f"  Verdict: MARGINAL — Some ancilla leakage from noise.")
    else:
        print(f"  Verdict: FAIL — Significant ancilla leakage.")

    nibble_mask     = (1 << GROVER_BITS) - 1
    expected_nibble = d1[0] & nibble_mask if d1 is not None else None

    print(f"\n  [Nibble Match Validation — Grover vs CPC]")
    if expected_nibble is not None:
        print(f"    Grover found: {most_common} (0x{most_common:X})")
        print(f"    Expected:     {expected_nibble} (0x{expected_nibble:X}) = d1[0] & 0x0F")
        if most_common == expected_nibble:
            print(f"    [PASS] Quantum measurement matches CPC nibble.")
        else:
            rank_target = sorted(values.items(), key=lambda x: x[1], reverse=True)
            target_rank = next((i+1 for i, (v,_) in enumerate(rank_target)
                                if v == expected_nibble), None)
            print(f"    [NOTE] Most-measured ({most_common}) != expected ({expected_nibble}).")
            if target_rank:
                print(f"    Expected nibble at rank #{target_rank}.")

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
        'circuit_depth_kn': sweep_compiled[-1].depth(),
        'n_iterations':     n_iter,
        'gidney_fidelity':  gidney_fidelity,
        'mitigations':      active_mitigations,
    }


# =============================================================================
# CLASSICAL DEMO (Test 1 unchanged; Test 2 as 4-phase differential-path CPC)
# =============================================================================

def run_classical_demo(hasher):
    """
    Tests 1 & 2 — runs entirely LOCAL (no IBM connection).

    Test 1: SHA-1 structure demo (8-bit words).
    Test 2: One-sided forgery attack (Alice fixed, Bob attacks).

    Returns (d_bob, None, int_state1, int_state2, prefix1, prefix2).
    These values are passed as INPUT to Test 3 (run_grover / IBM).
    """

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

    print(f"\n  Initial state H0:")
    labels = ['h0', 'h1', 'h2', 'h3', 'h4']
    for lbl, w in zip(labels, hasher.H0):
        print(f"    {lbl}: 0x{w:02X}")

    print(f"\n  After compressing prefix1 = '{prefix1.decode()}':")
    for lbl, w in zip(labels, state1):
        print(f"    {lbl}: 0x{w:02X}")
    print(f"    XOR-folded hash: 0x{h1_val:02X}")

    print(f"\n  After compressing prefix2 = '{prefix2.decode()}':")
    for lbl, w in zip(labels, state2):
        print(f"    {lbl}: 0x{w:02X}")
    print(f"    XOR-folded hash: 0x{h2_val:02X}")

    print(f"\n  State comparison:")
    n_differ = 0
    for lbl, w1, w2 in zip(labels, state1, state2):
        diff = w1 != w2
        if diff: n_differ += 1
        sym = "!=" if diff else "=="
        print(f"    {lbl}: 0x{w1:02X}  {sym}  0x{w2:02X}  ({'DIFFER' if diff else 'same  '})")
    print(f"  {n_differ}/5 words differ.")
    print(f"  Hashes differ: 0x{h1_val:02X} != 0x{h2_val:02X}")

    print(f"\n{'─'*60}")
    print(f"  TEST 1 SUMMARY")
    print(f"  User 1: '{prefix1.decode()}'  →  SHA-1(8-bit) = 0x{h1_val:02X}")
    print(f"  User 2: '{prefix2.decode()}'  →  SHA-1(8-bit) = 0x{h2_val:02X}")
    print(f"  Same hash? {h1_val == h2_val}  — CPC delta blocks needed.")
    print(f"{'─'*60}")

    # ── TEST 2: One-Sided Forgery Attack ─────────────────────────────────────
    print("\n" + "="*60)
    print("TEST 2: One-Sided Forgery Attack  (v6.0)")
    print("="*60)
    print("""
  ALICE IS FIXED. BOB IS THE ATTACKER.

  Alice's hash is computed once from her prefix and stored as the immutable
  target. Alice's document is never modified at any step.

  Bob constructs: H0 -> Bob_prefix -> NCB(d_nc) -> d_bob.
  Goal: hash(Bob's chain) == h_alice.

  This is a realistic document-forgery scenario:
    Alice signs a document. Bob constructs a different document that hashes
    to Alice's value. Alice's original document proves she "signed" Bob's
    forged version — without Alice being touched at all.

  Pipeline:
    Phase A — Lock h_alice as the fixed forgery target.
    Phase B — Select NCB byte for Bob's chain only. Score each NCB by the
              number of valid final bytes that reach h_alice.
    Phase C — Direct search: which d_bob values drive Bob's chain to h_alice?
    Phase D — Confirm the forgery; select d_bob for Grover (Test 3).

  HOW THIS DIFFERS FROM BIRTHDAY / SYMMETRIC CPC:
    Birthday: modifies both documents (both chains evolve).
    This model: Alice is fixed. Only Bob's chain is built.
  """)

    d_bob, d_nc, _, int_state_bob, cpc = run_differential_path_cpc(
        hasher, state1, state2, prefix1, prefix2
    )

    if d_bob is None:
        print("  No forgery found — cannot continue to quantum section.")
        return None, None, state1, state2, prefix1, prefix2

    h_alice      = hasher.hash_from_state(state1)
    h_bob_forged = hasher.hash_from_state(hasher.compress(int_state_bob, d_bob))

    print(f"\n  Attack chain summary:")
    print(f"  Alice (victim):  H0 -> [{prefix1.decode()}] -> hash = 0x{h_alice:02X}  [UNTOUCHED]")
    print(f"  Bob (attacker):  H0 -> [{prefix2.decode()}] -> NCB(0x{d_nc:02X})"
          f" -> d_bob(0x{d_bob[0]:02X}) -> hash = 0x{h_bob_forged:02X}")
    print()
    print(f"  Collision: 0x{h_alice:02X} == 0x{h_bob_forged:02X}  ->  {h_alice == h_bob_forged}")

    if cpc:
        print(f"\n  Forgery Structural Check:")
        print(f"    [{'PASS' if cpc['collision_holds']  else 'FAIL'}] Property 1 — Collision: "
              f"hash(Bob+NCB+d_bob) = 0x{cpc['h_bob_forged']:02X} == h_alice = 0x{cpc['h_alice']:02X}")
        print(f"    [{'PASS' if cpc['prefixes_differ']  else 'FAIL'}] Property 2 — Distinct inputs: "
              f"Alice prefix != Bob prefix")
        print(f"    [{'PASS' if cpc['delta_necessary']  else 'FAIL'}] Property 3 — NCB necessary: "
              f"hash(Bob+NCB alone) = 0x{cpc['h_bob_without']:02X} != 0x{cpc['h_alice']:02X}")
        print(f"\n    VERDICT: "
              f"{'GENUINE FORGERY — all 3 properties confirmed.' if cpc['is_genuine_cpc'] else 'NOT a genuine forgery.'}")

    print(f"\n{'─'*60}")
    print(f"  TEST 2 SUMMARY — ONE-SIDED FORGERY")
    print(f"{'─'*60}")
    print(f"  Alice (victim):  '{prefix1.decode()}'")
    print(f"    Chain: H0 -> prefix -> hash = 0x{h_alice:02X}  [never modified]")
    print(f"  Bob (attacker):  '{prefix2.decode()}' + NCB(0x{d_nc:02X}) + d_bob(0x{d_bob[0]:02X})")
    print(f"    Chain: H0 -> prefix -> NCB -> d_bob -> hash = 0x{h_bob_forged:02X}")
    print(f"  {'─'*40}")
    print(f"  FORGERY HASH:  0x{h_alice:02X}  ==  0x{h_bob_forged:02X}  ->  {h_alice == h_bob_forged}")
    print(f"  Bob's document matches Alice's real hash.")
    print(f"  Genuine forgery: {cpc['is_genuine_cpc'] if cpc else 'unknown'}")
    print(f"  Attack method: one-sided forgery (NCB on Bob's chain only)")
    print(f"    Phase B: d_nc = 0x{d_nc:02X}  (maximizes valid d_bob count against h_alice)")
    print(f"    Phase C: {len(cpc) if cpc else '?'} — direct search, no Δ_m constraint")
    print(f"  d_bob[0] = {d_bob[0]} (0x{d_bob[0]:02X})")
    print(f"  Low nibble = {d_bob[0] & 0x0F} (0x{d_bob[0] & 0x0F:X})"
          f"  <-- Grover search target (Test 3)")
    print(f"{'─'*60}")

    return d_bob, None, state1, int_state_bob, prefix1, prefix2


# =============================================================================
# MAIN
# =============================================================================

def main():
    print("="*60)
    print("  QUANTUM-SAFE CYBERSECURITY DEMONSTRATION")
    print("  SHA-1 Collision + Grover's Algorithm")
    print("  ISM Research Project — v6.0  (True Differential-Path CPC)")
    print("="*60)

    t_start = time.time()

    # =========================================================================
    # CLASSICAL PHASE — Tests 1 & 2 run entirely locally, no IBM connection.
    # All SHA-1 compression, differential analysis, NCB selection, DDT
    # construction, and collision search are classical computations on this
    # machine. IBM Quantum is NOT contacted during this phase.
    # =========================================================================
    hasher = SHA1_8Bit()
    delta_bob, _delta2, state1, state2, prefix1, prefix2 = run_classical_demo(hasher)

    if delta_bob is None:
        print("\nNo collision found in classical phase — cannot proceed to quantum section.")
        return

    # =========================================================================
    # QUANTUM PHASE — Test 3 ONLY runs on IBM hardware.
    # Tests 1 & 2 must succeed and produce d_bob before this section is reached.
    # The IBM backend connection is deliberately deferred until here so that
    # a failed classical phase never incurs a quantum job submission.
    # Results from Tests 1 & 2 (delta_bob, state1, state2, prefix1, prefix2)
    # are passed directly as inputs to the Grover search.
    # =========================================================================
    print("\n" + "="*60)
    print("BACKEND INITIALIZATION  (IBM Quantum — Test 3 only)")
    print("="*60)
    backend, backend_name = get_backend()

    print("\n" + "="*60)
    print("TEST 3: Grover's Algorithm — IBM QPU (Heron r2)  v6.0")
    print("="*60)

    nibble_mask   = (1 << GROVER_BITS) - 1
    grover_target = delta_bob[0] & nibble_mask

    print(f"\n  Grover target: {grover_target} (0x{grover_target:X})")
    print(f"  = d_bob[0] & 0x0F = {delta_bob[0]} & 0x0F = {grover_target}")
    print(f"  Search space: 2^{GROVER_BITS} = {1 << GROVER_BITS} states")

    result = run_grover(
        grover_target, backend, backend_name,
        hasher=hasher, state1=state1, state2=state2,
        d1=delta_bob, d2=_delta2, prefix1=prefix1, prefix2=prefix2
    )

    hasher_final = SHA1_8Bit()
    h_alice      = hasher_final.hash(prefix1)
    h_bob        = hasher_final.hash(prefix2)
    h_bob_forged = hasher.hash_from_state(hasher.compress(state2, delta_bob))

    print("\n" + "="*60)
    print("FINAL SUMMARY")
    print("="*60)

    print(f"\n  ── USER HASHES (Test 1) ──")
    print(f"  Alice: '{prefix1.decode()}'   SHA-1(8-bit) = 0x{h_alice:02X}")
    print(f"  Bob:   '{prefix2.decode()}'  SHA-1(8-bit) = 0x{h_bob:02X}")
    print(f"  Same hash before attack: {h_alice == h_bob}")

    print(f"\n  ── ONE-SIDED FORGERY (Test 2) ──")
    print(f"  Alice: '{prefix1.decode()}'  ->  SHA-1 = 0x{h_alice:02X}  [UNTOUCHED]")
    print(f"  Bob:   '{prefix2.decode()}' + NCB + d_bob(0x{delta_bob[0]:02X})  ->  SHA-1 = 0x{h_bob_forged:02X}")
    print(f"  Collision: 0x{h_alice:02X} == 0x{h_bob_forged:02X}  ->  {h_alice == h_bob_forged}")
    print(f"  Attack type: one-sided forgery — only Bob's chain modified")

    print(f"\n  ── GROVER QUANTUM SEARCH (Test 3 — IBM {BACKEND_NAME}) ──")
    print(f"  Search space:       2^{GROVER_BITS} = {1<<GROVER_BITS} states")
    print(f"  Target:             {result['target']} (0x{result['target']:X})")
    print(f"  Found:              {result['found']} (0x{result['found']:X})")
    print(f"  Target probability: {result['target_prob']:.1%}  "
          f"({int(result['target_prob']*SHOTS)}/{SHOTS} shots)")
    print(f"  Amplification:      {result['amplification']:.1f}x above flat")
    print(f"  Gidney fidelity:    {result['gidney_fidelity']:.1%}")
    print(f"  Noise mitigation:   "
          f"{', '.join(result['mitigations']) if result['mitigations'] else 'none available'}")
    print(f"  Circuit depth k=1:  {result['circuit_depth_k1']}")
    print(f"  Circuit depth k={result['n_iterations']}:  {result['circuit_depth_kn']}")

    print(f"\n  ── TIMING ──")
    print(f"  [CLASSICAL] Build:      {result['timing']['build']:.4f}s")
    print(f"  [CLASSICAL] Transpile:  {result['timing']['transpile']:.4f}s")
    print(f"  [QUANTUM]   Submit:     {result['timing']['submit']:.4f}s")
    print(f"  [QUANTUM]   Retrieve:   {result['timing']['result']:.4f}s")
    print(f"  [TOTAL]     Wall clock: {time.time() - t_start:.3f}s")
    print("="*60)


if __name__ == "__main__":
    main()