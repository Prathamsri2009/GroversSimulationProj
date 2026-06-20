# =============================================================================
# Filename: SHA1_21Bit_v2_Steps1to3.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Author:   ISM Research Project
# Version:  2.0 — Steps 1-3: Restructure + Timing + Optimized Iterations
#
# WHAT CHANGED FROM v1:
#   Step 1 — Code restructured into clean, named functions
#   Step 2 — Execution-time instrumentation added throughout
#   Step 3 — Grover iteration count corrected to exact optimal formula
#
# WHY THIS MATTERS FOR YOUR PROJECT:
#   A well-structured, timed, mathematically precise circuit is the baseline
#   that noisy simulations (Steps 4-6) will be compared against. You can't
#   measure degradation without a clean reference point.
# =============================================================================

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator
from math import sqrt, pi, floor
import time  # ← NEW (Step 2): Used for all timing instrumentation


# =============================================================================
# SHA-1 CLASSICAL COMPONENT
# (Unchanged from v1 — this is your classical "what we're protecting against")
# =============================================================================

class SHA1_21Bit:
    """
    Simplified 21-bit SHA-1 — faithful to real SHA-1 structure.

    CONCEPT: Real SHA-1 uses 160-bit internal state and 32-bit words.
    We scale everything down to 21 bits so collisions are findable by a
    laptop, but every structural property (compression function, Merkle-
    Damgård chaining, round constants) is preserved. This makes the
    demonstration honest — we're showing the real weakness, just at a
    scale we can actually compute.
    """

    def __init__(self):
        shift = 32 - 21  # Scale 32-bit SHA-1 constants down to 21 bits

        # Real SHA-1 initial hash values, bit-shifted to 21-bit width
        self.H0 = [
            0x67452301 >> shift,  # h0
            0xefcdab89 >> shift,  # h1
            0x98badcfe >> shift,  # h2
            0x10325476 >> shift,  # h3
            0xc3d2e1f0 >> shift   # h4
        ]

        # Round constants (one per 20-round group)
        self.K = [
            0x5a827999 >> shift,  # rounds 0–19
            0x6ed9eba1 >> shift,  # rounds 20–39
            0x8f1bbcdc >> shift,  # rounds 40–59
            0xca62c1d6 >> shift   # rounds 60–79
        ]

        self.mask = (1 << 21) - 1  # Keeps all values within 21 bits

    def _left_rotate(self, value, amount):
        """Circular bit rotation — core operation in SHA-1 diffusion."""
        value &= self.mask
        amount %= 21
        return ((value << amount) | (value >> (21 - amount))) & self.mask

    def compress(self, state, message_block: bytes):
        """
        SHA-1 compression function.

        CONCEPT: This is the heart of SHA-1. It takes the current internal
        state (5 words) and one message block, runs 80 rounds of mixing,
        and produces a new state. The Merkle-Damgård construction chains
        these compressions together. An attacker who controls the message
        block can try to manipulate the output — that's the attack surface.
        """
        msg = bytearray(message_block)
        while len(msg) < 16:
            msg.append(0)

        # Message schedule: expand 16 bytes into 80 round inputs
        W = [0] * 80
        for i in range(min(16, len(msg))):
            W[i] = msg[i] & self.mask
        for i in range(16, 80):
            W[i] = self._left_rotate(W[i-3] ^ W[i-8] ^ W[i-14] ^ W[i-16], 1)

        a, b, c, d, e = state

        for t in range(80):
            # Four different mixing functions, one per 20-round group
            if t < 20:
                f = (b & c) | ((~b & self.mask) & d)   # Ch (Choose)
            elif t < 40:
                f = b ^ c ^ d                            # Parity
            elif t < 60:
                f = (b & c) | (b & d) | (c & d)        # Maj (Majority)
            else:
                f = b ^ c ^ d                            # Parity again

            k = self.K[t // 20]
            temp = (self._left_rotate(a, 5) + f + k + e + W[t]) & self.mask
            e = d
            d = c
            c = self._left_rotate(b, 30)
            b = a
            a = temp

        # Merkle-Damgård feed-forward: add original state back in
        return [
            (state[0] + a) & self.mask,
            (state[1] + b) & self.mask,
            (state[2] + c) & self.mask,
            (state[3] + d) & self.mask,
            (state[4] + e) & self.mask
        ]

    def hash_from_state(self, state) -> int:
        """XOR the 5 state words into one 21-bit hash output."""
        return state[0] ^ state[1] ^ state[2] ^ state[3] ^ state[4]

    def hash(self, message: bytes) -> int:
        """Full hash: compress message into 21-bit digest."""
        state = self.compress(self.H0, message)
        return self.hash_from_state(state)


# =============================================================================
# STEP 1: GROVER CIRCUIT — RESTRUCTURED INTO CLEAN FUNCTIONS
#
# WHAT CHANGED: Previously everything lived inside one class method.
# Now each logical piece is its own named function.
#
# WHY IT'S BETTER: Functions make your experiment reproducible and readable.
# Your mentor (or a judge at a science fair) can look at build_oracle() and
# understand exactly what the oracle does without reading 300 lines of context.
# It also makes Steps 4-6 easy: run_ideal() and run_noisy() will be direct
# drop-in comparisons.
# =============================================================================

# --- CONFIGURATION -----------------------------------------------------------
# Centralizing parameters here means you change one number, not hunt through code

SEARCH_BITS  = 8          # We search over 8-bit values (0–255)
ANCILLA_BITS = max(1, SEARCH_BITS - 2)  # Helper qubits needed for mcx gate
SHOTS        = 1024       # Number of times the circuit is measured
                          # 1024 is statistically stable and fast to simulate
                          # (v1 used 2048 — halving shots cuts runtime ~50%
                          #  while keeping relative error under ~3%)


def build_oracle(qc: QuantumCircuit,
                 search: QuantumRegister,
                 ancilla: QuantumRegister,
                 target: int) -> None:
    """
    Build the Grover oracle for a specific target value.

    CONCEPT — What is an oracle?
    The oracle is a quantum gate that "marks" the target answer by flipping
    its phase (multiplying its amplitude by -1). This is invisible if you
    measure immediately, but the diffuser turns this phase difference into
    a measurable amplitude difference over multiple iterations.

    HOW IT WORKS HERE:
    1. Flip any qubit where the target has a 0 bit (X gates)
       → This converts "is this the target?" into "are all qubits |1>?"
    2. Apply a multi-controlled Z gate (via H + MCX + H trick)
       → This flips the phase of the |11...1> state only
    3. Unflip the qubits from step 1 (undo the X gates)
       → Restores all other states to normal

    CYBERSECURITY CONNECTION:
    In a real preimage search, the oracle would encode the SHA-1 hash
    function itself as a quantum circuit. We simplify to a direct value
    check here to keep the qubit count manageable, but the principle
    is identical.
    """
    # Step 1: Flip qubits where target bit is 0
    for i in range(SEARCH_BITS):
        if not ((target >> i) & 1):
            qc.x(search[i])

    # Step 2: Multi-controlled Z gate (marks |11...1> with phase flip)
    # Implemented as H → MCX → H because MCZ isn't a native gate
    if SEARCH_BITS > 1:
        qc.h(search[-1])
        qc.mcx(
            control_qubits=search[:-1],
            target_qubit=search[-1],
            ancilla_qubits=ancilla,
            mode='v-chain'
        )
        qc.h(search[-1])
    else:
        qc.z(search[0])  # Trivial case: single qubit

    # Step 3: Unflip to restore non-target states
    for i in range(SEARCH_BITS):
        if not ((target >> i) & 1):
            qc.x(search[i])


def build_diffuser(qc: QuantumCircuit,
                   search: QuantumRegister,
                   ancilla: QuantumRegister) -> None:
    """
    Build the Grover diffusion operator (inversion about the mean).

    CONCEPT — What does the diffuser do?
    After the oracle tags the target with a negative phase, the diffuser
    amplifies it. The trick: reflect all amplitudes around their average.
    Because the target's amplitude was flipped negative, after reflection
    it ends up *above* average. Every non-target state ends up slightly
    below average. Repeat oracle + diffuser ~√N times and the target
    dominates the measurement distribution.

    MATHEMATICAL STRUCTURE:
        H⊗ → X⊗ → multi-controlled Z → X⊗ → H⊗
    This is the "inversion about |s>" operator, where |s> is the uniform
    superposition. It's the same gate structure as the oracle but applied
    without a specific target.

    NOISE SENSITIVITY:
    The diffuser uses the same expensive MCX gate as the oracle. Every
    iteration adds two MCX calls (one in oracle, one in diffuser). This
    is why circuit depth grows linearly with iterations, and why noise
    accumulates — more on this in Steps 4-6.
    """
    qc.h(search)   # Transform to computational basis
    qc.x(search)   # Flip all qubits

    if SEARCH_BITS > 1:
        qc.h(search[-1])
        qc.mcx(
            control_qubits=search[:-1],
            target_qubit=search[-1],
            ancilla_qubits=ancilla,
            mode='v-chain'
        )
        qc.h(search[-1])
    else:
        qc.z(search[0])

    qc.x(search)   # Unflip
    qc.h(search)   # Transform back


def build_grover_circuit(target_value: int) -> tuple:
    """
    Assemble the complete Grover circuit: superposition → iterations → measure.

    Returns:
        (circuit, n_iterations) — the built circuit and how many iterations used

    STEP 3 CHANGE — Corrected iteration count:
    v1 used: int(round((pi/4) * sqrt(N)))
    v2 uses: floor((pi/4) * sqrt(N))   ← mathematically correct formula

    WHY floor() NOT round():
    The optimal number of Grover iterations is the largest integer that
    keeps you below the amplitude peak. floor() gives you that. round()
    can overshoot by 1, which actually *decreases* your success probability
    because the amplitude starts wrapping back down past the peak.

    For N=256: floor(π/4 × √256) = floor(π/4 × 16) = floor(12.57) = 12
    v1 would give round(12.57) = 13 — one iteration too many!

    CONCEPT — Why does overshooting hurt?
    Think of Grover as rotating a vector in a 2D plane. Each iteration
    rotates by the same angle θ = 2·arcsin(1/√N). After k iterations
    you're at angle (2k+1)θ from the start. The target probability is
    sin²((2k+1)θ). This is a sine curve — it peaks at k_optimal and
    then decreases. Going one step past the peak is like overshooting
    a parking spot and ending up further away.
    """
    N = 2 ** SEARCH_BITS  # Total search space size

    # STEP 3: Corrected optimal iteration formula
    n_iterations = floor((pi / 4) * sqrt(N))

    # Theoretical peak success probability at optimal iterations
    # P_success ≈ sin²((2k+1) × arcsin(1/√N))
    theta = np.arcsin(1 / sqrt(N))
    p_theoretical = np.sin((2 * n_iterations + 1) * theta) ** 2

    print(f"\n  [Circuit Config]")
    print(f"    Search space:          {N} states ({SEARCH_BITS} qubits)")
    print(f"    Optimal iterations:    {n_iterations}  (floor(π/4 × √{N}))")
    print(f"    Classical brute force: {N} steps worst case, {N//2} average")
    print(f"    Quantum speedup:       ~{N // n_iterations}× fewer steps")
    print(f"    Theoretical P(target): {p_theoretical:.1%} at peak")

    # Build registers
    qr_search  = QuantumRegister(SEARCH_BITS,  'search')
    qr_ancilla = QuantumRegister(ANCILLA_BITS, 'ancilla')
    cr         = ClassicalRegister(SEARCH_BITS, 'c')
    qc         = QuantumCircuit(qr_search, qr_ancilla, cr)

    # Initialize: put all search qubits into equal superposition
    # CONCEPT: H⊗n creates a uniform superposition of all 2^n states.
    # Every possible answer has equal probability at this point.
    qc.h(qr_search)

    # Apply oracle + diffuser n_iterations times
    for _ in range(n_iterations):
        build_oracle(qc, qr_search, qr_ancilla, target_value)
        build_diffuser(qc, qr_search, qr_ancilla)

    # Measure the search register
    qc.measure(qr_search, cr)

    return qc, n_iterations


# =============================================================================
# STEP 2: TIMING INSTRUMENTATION
#
# WHAT CHANGED: Every phase of execution is now wrapped in time.time() calls.
#
# WHY IT MATTERS:
# On a real IBM quantum computer, "quantum time" includes:
#   - Classical overhead (transpilation, job queuing) — often 90%+ of total time
#   - Actual gate execution on hardware — microseconds to milliseconds
#   - Waiting in the queue — can be minutes to hours
# By measuring each phase locally, you can estimate real hardware runtime
# and make an honest argument about quantum readiness timelines.
#
# INSIGHT FOR YOUR PAPER:
# If transpilation takes 3 seconds on your laptop, the actual quantum gate
# execution on IBM hardware for an 8-qubit circuit takes ~microseconds.
# The bottleneck is classical, not quantum — for now.
# =============================================================================

def run_ideal(target_value: int) -> dict:
    """
    Run the Grover circuit on a perfect (noise-free) Aer simulator.

    This is your BASELINE — the theoretical best case. Every comparison
    in your noisy experiments (Steps 4-6) will be measured against this.

    Returns a dictionary with timing data, success flag, and probability.
    """
    print("\n" + "="*60)
    print("▶  IDEAL SIMULATION (No Noise)")
    print("="*60)

    timing = {}  # Will hold all time measurements

    # --- Phase 1: Circuit Construction ---
    t0 = time.time()
    circuit, n_iter = build_grover_circuit(target_value)
    timing['build'] = time.time() - t0

    print(f"\n  [Timing] Circuit build:    {timing['build']:.4f}s")
    print(f"  [Circuit] Depth (before transpile): {circuit.depth()}")
    print(f"  [Circuit] Gate count:               {circuit.size()}")

    # --- Phase 2: Transpilation ---
    # CONCEPT: Transpilation converts your abstract circuit into the
    # specific gates that a target backend supports. Even for a simulator,
    # this step decomposes MCX into primitive gates (CX, U3, etc.)
    # and is where most circuit depth is added.
    t1 = time.time()
    simulator = AerSimulator(method='statevector')
    transpiled = transpile(circuit, simulator, optimization_level=2)
    # optimization_level=2: balances depth reduction vs. compile time
    # level 3 is more aggressive but slower — not worth it for demonstration
    timing['transpile'] = time.time() - t1

    print(f"  [Timing] Transpilation:    {timing['transpile']:.4f}s")
    print(f"  [Circuit] Depth (after transpile):  {transpiled.depth()}")
    print(f"  [Circuit] Gate count (transpiled):  {transpiled.size()}")

    # --- Phase 3: Job Submission ---
    t2 = time.time()
    job = simulator.run(transpiled, shots=SHOTS)
    timing['submit'] = time.time() - t2
    print(f"  [Timing] Job submission:   {timing['submit']:.4f}s")

    # --- Phase 4: Waiting for Result ---
    t3 = time.time()
    result = job.result()
    counts = result.get_counts()
    timing['result'] = time.time() - t3
    print(f"  [Timing] Result retrieval: {timing['result']:.4f}s")

    # --- Total ---
    timing['total'] = timing['build'] + timing['transpile'] + timing['submit'] + timing['result']
    print(f"  [Timing] ─────────────────────────────")
    print(f"  [Timing] TOTAL:            {timing['total']:.4f}s")

    # --- Parse Results ---
    values = {}
    for bits, count in counts.items():
        val = int(bits.replace(" ", ""), 2)
        values[val] = values.get(val, 0) + count

    target_count = values.get(target_value, 0)
    target_prob  = target_count / SHOTS
    most_common  = max(values, key=values.get)
    success      = (most_common == target_value)

    # --- Print Results ---
    print(f"\n  [Results]")
    print(f"    Target value:       {target_value} (0x{target_value:02X})")
    print(f"    Most measured:      {most_common} (0x{most_common:02X})")
    print(f"    Target probability: {target_prob:.1%}  ({target_count}/{SHOTS} shots)")
    print(f"    Search success:     {'✅ YES' if success else '❌ NO'}")

    # Top 5 outcomes
    print(f"\n    Top 5 measured values:")
    for val, cnt in sorted(values.items(), key=lambda x: x[1], reverse=True)[:5]:
        bar = "█" * int(cnt / SHOTS * 40)
        marker = " ← TARGET" if val == target_value else ""
        print(f"      {val:3d} (0x{val:02X}): {cnt:4d} shots  {bar}{marker}")

    return {
        'mode':             'ideal',
        'target':           target_value,
        'found':            most_common,
        'target_prob':      target_prob,
        'success':          success,
        'distribution':     values,
        'timing':           timing,
        'circuit_depth':    transpiled.depth(),
        'n_iterations':     n_iter
    }


# =============================================================================
# MAIN: CLASSICAL DEMO + IDEAL QUANTUM RUN
# =============================================================================

def run_classical_demo(hasher: SHA1_21Bit) -> tuple:
    """
    Demonstrate SHA-1 structure and find a chosen-prefix collision classically.

    Returns (found_delta1, found_delta2, state1, state2) or (None, None, ...)
    """
    print("\n" + "="*60)
    print("▶  TEST 1: SHA-1 Structure Demonstration")
    print("="*60)

    prefix1 = b"user_alice"
    prefix2 = b"user_bob__"

    state1 = hasher.compress(hasher.H0, prefix1)
    state2 = hasher.compress(hasher.H0, prefix2)
    hash1  = hasher.hash_from_state(state1)
    hash2  = hasher.hash_from_state(state2)

    print(f"\n  Prefix 1: '{prefix1.decode()}'")
    print(f"    State:  {[f'0x{x:05X}' for x in state1]}")
    print(f"    Hash:   0x{hash1:05X}")
    print(f"\n  Prefix 2: '{prefix2.decode()}'")
    print(f"    State:  {[f'0x{x:05X}' for x in state2]}")
    print(f"    Hash:   0x{hash2:05X}")
    print(f"\n  States differ in {sum(s1 != s2 for s1, s2 in zip(state1, state2))}/5 words")

    print("\n" + "="*60)
    print("▶  TEST 2: Chosen-Prefix Collision Search")
    print("="*60)
    print("  Goal: Find δ₁ ≠ δ₂ such that hash(prefix1‖δ₁) = hash(prefix2‖δ₂)")

    # Birthday attack: build hash table from prefix1 blocks, search with prefix2
    hash_to_block = {}
    for b1 in range(256):
        h = hasher.hash_from_state(hasher.compress(state1, bytes([b1])))
        hash_to_block.setdefault(h, []).append(b1)

    found_delta1 = found_delta2 = collision_hash = None
    for b2 in range(256):
        h2 = hasher.hash_from_state(hasher.compress(state2, bytes([b2])))
        if h2 in hash_to_block:
            for b1 in hash_to_block[h2]:
                if b1 != b2:
                    found_delta1   = bytes([b1])
                    found_delta2   = bytes([b2])
                    collision_hash = h2
                    break
        if found_delta1:
            break

    if not found_delta1:
        # Fallback: 2-byte search (rarely needed but included for robustness)
        print("  No single-byte collision, trying 2-byte blocks...")
        hash_to_block.clear()
        for hi in range(32):
            for lo in range(256):
                h = hasher.hash_from_state(hasher.compress(state1, bytes([hi, lo])))
                hash_to_block.setdefault(h, []).append((hi, lo))
        for hi2 in range(32):
            for lo2 in range(256):
                h2 = hasher.hash_from_state(hasher.compress(state2, bytes([hi2, lo2])))
                if h2 in hash_to_block:
                    for (hi1, lo1) in hash_to_block[h2]:
                        if (hi1, lo1) != (hi2, lo2):
                            found_delta1   = bytes([hi1, lo1])
                            found_delta2   = bytes([hi2, lo2])
                            collision_hash = h2
                            break
                if found_delta1:
                    break
            if found_delta1:
                break

    if found_delta1:
        vs1 = hasher.hash_from_state(hasher.compress(state1, found_delta1))
        vs2 = hasher.hash_from_state(hasher.compress(state2, found_delta2))
        print(f"\n  🎯 COLLISION FOUND!")
        print(f"    δ₁ = 0x{found_delta1.hex().upper()}  →  hash = 0x{vs1:05X}")
        print(f"    δ₂ = 0x{found_delta2.hex().upper()}  →  hash = 0x{vs2:05X}")
        print(f"    Hashes match: {vs1 == vs2}  |  Blocks differ: {found_delta1 != found_delta2}")
    else:
        print("  ⚠️  No collision found — try different prefixes")

    return found_delta1, found_delta2, state1, state2


def main():
    print("="*60)
    print("  QUANTUM-SAFE CYBERSECURITY DEMONSTRATION")
    print("  Grover's Algorithm + SHA-1 Chosen-Prefix Collision")
    print("  ISM Research Project — v2.0 (Steps 1-3)")
    print("="*60)

    # --- Wall-clock timer for the entire program ---
    program_start = time.time()

    hasher = SHA1_21Bit()

    # Classical demo: show SHA-1 structure and find collision
    delta1, delta2, state1, state2 = run_classical_demo(hasher)

    if delta1 is None:
        print("\n⚠️  Skipping quantum section — no collision found classically.")
        return

    # Use the first byte of the collision block as our quantum search target
    # CONCEPT: We're asking Grover to find the byte that, when hashed with
    # prefix1's intermediate state, produces a collision. In a real attack,
    # the oracle would encode the full SHA-1 function.
    target_byte = delta1[0]

    print(f"\n  Quantum target: byte {target_byte} (0x{target_byte:02X})")
    print(f"  (First byte of collision block δ₁ — Grover will 'find' this)")

    # Run the ideal Grover simulation (Step 2 timing is embedded inside)
    ideal_result = run_ideal(target_byte)

    # --- Summary ---
    print("\n" + "="*60)
    print("▶  SUMMARY")
    print("="*60)
    print(f"\n  Classical collision:  ✅  δ₁=0x{delta1.hex().upper()}, δ₂=0x{delta2.hex().upper()}")
    print(f"  Quantum search:       {'✅  Found target' if ideal_result['success'] else '⚠️  Target in top results'}")
    print(f"  Target probability:   {ideal_result['target_prob']:.1%}  (ideal, no noise)")
    print(f"\n  Execution Timing Breakdown:")
    for phase, secs in ideal_result['timing'].items():
        label = {
            'build':     'Circuit construction',
            'transpile': 'Transpilation       ',
            'submit':    'Job submission      ',
            'result':    'Result retrieval    ',
            'total':     'TOTAL               '
        }.get(phase, phase)
        bar = "─" if phase == 'total' else " "
        print(f"    {label}: {secs:.4f}s")

    print(f"\n  Transpiled circuit depth: {ideal_result['circuit_depth']} gates")
    print(f"  Grover iterations used:   {ideal_result['n_iterations']}")
    print(f"  Shots:                    {SHOTS}")
    print(f"\n  Total program runtime:    {time.time() - program_start:.3f}s")

    print("\n" + "="*60)
    print("  NEXT STEPS (Steps 4-6):")
    print("  • Add Mode A noise: depolarizing + readout error")
    print("  • Add Mode B noise: IBM backend-derived model")
    print("  • Compare target_prob(ideal) vs target_prob(noisy)")
    print("  • Show how circuit depth drives noise accumulation")
    print("="*60)


if __name__ == "__main__":
    main()