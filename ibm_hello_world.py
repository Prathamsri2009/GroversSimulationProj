# =============================================================================
# Filename: ibm_hello_world.py
# Project:  Quantum-Safe Cybersecurity Demonstration
# Purpose:  Verify real IBM Quantum hardware access BEFORE running the full
#           Grover simulation. Run this first. If it prints a job result,
#           your credentials and ibm_fez access are confirmed working.
#
# WHAT THIS DOES:
#   1. Connects to IBM Quantum using your saved credentials
#   2. Selects ibm_fez (Heron r2 QPU, 156 qubits)
#   3. Builds the smallest possible quantum circuit (2 qubits, Bell state)
#   4. Transpiles it correctly for the Heron r2 backend
#   5. Submits it as a real hardware job via the SamplerV2 primitive
#   6. Prints job ID, status, and measurement results
#
# WHY A BELL STATE?
#   A Bell state (|00> + |11>) / sqrt(2) is the standard "hello world" of
#   quantum computing. It requires only 2 qubits and 2 gates (H + CNOT),
#   so it runs fast and cheap on real hardware. If you measure it many times
#   you should get roughly 50% "00" and 50% "11" — any other result means
#   something went wrong with the hardware or your circuit.
#
# HOW TO RUN:
#   python ibm_hello_world.py
#
# EXPECTED OUTPUT (real hardware):
#   Backend:    ibm_fez
#   Job ID:     <some long string>
#   Job status: QUEUED -> RUNNING -> DONE
#   Result:     {'00': ~64, '11': ~64}  (roughly 50/50)
#
# IF ibm_fez IS NOT AVAILABLE ON YOUR PLAN:
#   Set LIST_BACKENDS = True below to print all backends you can access,
#   then change BACKEND_NAME to one that shows up.
# =============================================================================

import time
from qiskit import QuantumCircuit
from qiskit_ibm_runtime import QiskitRuntimeService
from qiskit_ibm_runtime import SamplerV2 as Sampler
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager

# =============================================================================
# CONFIGURATION
# =============================================================================

BACKEND_NAME  = 'ibm_fez'   # Heron r2 (156 qubits) — change if unavailable
SHOTS         = 128          # Small shot count — just enough to verify access.
                             # Real hardware charges against your monthly quota.
LIST_BACKENDS = False        # Set True to print all backends you can access
                             # before attempting to run. Useful for diagnosing
                             # access errors.

# =============================================================================
# MAIN HELLO WORLD TEST
# =============================================================================

def run_hello_world():
    print("=" * 60)
    print("  IBM QUANTUM HARDWARE — HELLO WORLD TEST")
    print("  Target backend: " + BACKEND_NAME + "  (Heron r2)")
    print("=" * 60)

    t_start = time.time()

    # ── STEP 1: Connect to IBM Quantum ────────────────────────────────────────
    # QiskitRuntimeService() with no arguments loads your saved credentials.
    # To save credentials for the first time, run once in a Python shell:
    #   from qiskit_ibm_runtime import QiskitRuntimeService
    #   QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_API_KEY')
    print("\n[1] Connecting to IBM Quantum...")
    try:
        service = QiskitRuntimeService()
        print(f"    Connected successfully.")
    except Exception as e:
        print(f"    ERROR: Could not connect to IBM Quantum.")
        print(f"    Details: {e}")
        print(f"    Fix: Run QiskitRuntimeService.save_account(channel='ibm_quantum', token='YOUR_KEY') once.")
        return

    # Optional: list all accessible backends to help pick the right one
    if LIST_BACKENDS:
        print("\n  Available backends on your account:")
        for b in service.backends():
            try:
                status = b.status().status_msg
            except Exception:
                status = "unknown"
            print(f"    {b.name}  ({b.num_qubits} qubits)  —  {status}")
        print()

    # ── STEP 2: Select the Heron r2 backend ───────────────────────────────────
    # service.backend() fetches the live backend object with real calibration
    # data — gate error rates, qubit connectivity, T1/T2 coherence times.
    # ibm_fez is a 156-qubit Heron r2 processor (second generation Heron).
    print(f"\n[2] Selecting backend: {BACKEND_NAME}...")
    try:
        backend = service.backend(BACKEND_NAME)
        print(f"    Backend name:    {backend.name}")
        print(f"    Qubits:          {backend.num_qubits}")
        try:
            status_msg = backend.status().status_msg
        except Exception:
            status_msg = "(status unavailable)"
        print(f"    Status:          {status_msg}")
    except Exception as e:
        print(f"    ERROR: Could not access {BACKEND_NAME}.")
        print(f"    Details: {e}")
        print(f"    Fix: Set LIST_BACKENDS = True at the top of this file to see")
        print(f"         what backends your account can access, then update BACKEND_NAME.")
        return

    # ── STEP 3: Build the hello world circuit ─────────────────────────────────
    # A 2-qubit Bell state: apply H to qubit 0, then CNOT with qubit 0 as
    # control and qubit 1 as target. This entangles them — measuring one
    # instantly determines the other. Result should be ~50% |00>, ~50% |11>.
    print(f"\n[3] Building Bell state circuit (2 qubits, 2 gates)...")
    qc = QuantumCircuit(2)
    qc.h(0)      # Hadamard: puts qubit 0 into superposition (|0> + |1>) / sqrt(2)
    qc.cx(0, 1)  # CNOT: entangles qubit 1 with qubit 0
    qc.measure_all()

    print(f"    Circuit depth:  {qc.depth()} layers")
    print(f"    Gate count:     {qc.size()} gates")
    print(f"    Circuit diagram:")
    print(qc.draw(output='text', fold=60))

    # ── STEP 4: Transpile for the Heron r2 backend ────────────────────────────
    # generate_preset_pass_manager is the modern Qiskit 2.x transpilation API.
    # It replaces the older transpile() function for hardware runs.
    # optimization_level=1: fast compile, good enough for a hello world test.
    # The pass manager maps your abstract qubits to real physical qubits on
    # the Heron r2 chip that are actually connected to each other.
    print(f"\n[4] Transpiling for {BACKEND_NAME} (Heron r2)...")
    t_transpile_start = time.time()
    pm = generate_preset_pass_manager(backend=backend, optimization_level=1)
    isa_circuit = pm.run(qc)   # ISA = Instruction Set Architecture — hardware-ready circuit
    t_transpile = time.time() - t_transpile_start

    print(f"    Transpile time:          {t_transpile:.3f}s")
    print(f"    Transpiled depth:        {isa_circuit.depth()} layers")
    print(f"    Transpiled gate count:   {isa_circuit.size()} gates")

    # ── STEP 5: Submit job via SamplerV2 ──────────────────────────────────────
    # SamplerV2 is IBM's modern runtime primitive for running circuits and
    # getting measurement counts. It replaces the older backend.run() pattern.
    # The Sampler handles job queuing, error mitigation hooks, and result
    # packaging automatically.
    print(f"\n[5] Submitting job to {BACKEND_NAME}...")
    print(f"    Shots: {SHOTS}")
    t_submit_start = time.time()
    sampler = Sampler(backend)
    job = sampler.run([isa_circuit], shots=SHOTS)
    t_submit = time.time() - t_submit_start

    print(f"    Job submitted in:  {t_submit:.3f}s")
    print(f"    Job ID:            {job.job_id()}")
    print(f"    Initial status:    {job.status()}")

    # ── STEP 6: Wait for result ────────────────────────────────────────────────
    # job.result() blocks until the job is done.
    # On real hardware this typically takes 30 seconds to several minutes
    # depending on the queue. The Heron r2 is generally fast compared to
    # older Eagle/Falcon processors.
    print(f"\n[6] Waiting for result (this may take 30–300s on real hardware)...")
    t_wait_start = time.time()
    try:
        result = job.result()
        t_wait = time.time() - t_wait_start
        print(f"    Result received in:  {t_wait:.3f}s")
    except Exception as e:
        print(f"    ERROR waiting for result: {e}")
        print(f"    Job ID was: {job.job_id()}")
        print(f"    Retrieve later with: service.job('{job.job_id()}').result()")
        return

    # ── STEP 7: Parse and display results ────────────────────────────────────
    # SamplerV2 returns a PrimitiveResult. We extract the BitArray and convert
    # it to a plain counts dictionary for readable output.
    pub_result = result[0]                       # First (only) PUB result
    counts = pub_result.data.meas.get_counts()   # BitArray -> dict

    print(f"\n" + "=" * 60)
    print(f"  RESULTS")
    print(f"=" * 60)
    print(f"  Backend:           {backend.name}  (Heron r2)")
    print(f"  Job ID:            {job.job_id()}")
    print(f"  Job final status:  {job.status()}")
    print(f"  Shots:             {SHOTS}")
    print(f"\n  Measurement counts:")
    total = sum(counts.values())
    for bitstring, count in sorted(counts.items(), key=lambda x: x[1], reverse=True):
        pct = count / total * 100
        bar = "=" * int(pct / 2)
        print(f"    |{bitstring}>  :  {count:4d} shots  ({pct:5.1f}%)  [{bar}]")

    print(f"\n  Expected (ideal):  ~50% |00>, ~50% |11>")
    p00 = counts.get('00', counts.get('0 0', 0)) / total * 100
    p11 = counts.get('11', counts.get('1 1', 0)) / total * 100
    print(f"  Actual:            {p00:.1f}% |00>, {p11:.1f}% |11>")
    deviation = abs((p00 + p11) - 100)
    print(f"  Non-Bell outcomes: {deviation:.1f}%  (hardware noise + readout error)")

    print(f"\n  Timing Summary:")
    print(f"    [CLASSICAL] Transpile:       {t_transpile:.3f}s")
    print(f"    [QUANTUM]   Submit:          {t_submit:.3f}s")
    print(f"    [QUANTUM]   Wait for result: {t_wait:.3f}s")
    print(f"    [QUANTUM]   Subtotal:        {t_submit + t_wait:.3f}s")
    print(f"    [TOTAL]     Wall clock:      {time.time() - t_start:.3f}s")

    print(f"\n{'=' * 60}")
    final_status = job.status()
    # job.status() returns a string in modern qiskit-ibm-runtime
    if str(final_status).upper() in ('DONE', 'JOBSTATUS.DONE'):
        print(f"  HARDWARE ACCESS CONFIRMED — {BACKEND_NAME} is working.")
        print(f"  You are ready to run the full Grover simulation.")
    else:
        print(f"  Job status: {final_status} — check IBM Quantum dashboard.")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    run_hello_world()