from qiskit import QuantumCircuit
from qiskit_aer import AerSimulator
from qiskit.visualization import plot_histogram
import matplotlib.pyplot as plt

# Create circuit
qc = QuantumCircuit(1, 1)
qc.h(0)
qc.measure(0, 0)

# Run simulation
simulator = AerSimulator()
result = simulator.run(qc).result()
counts = result.get_counts()

print(counts)
#plot_histogram(counts)
#plt.show()
print(qc)




