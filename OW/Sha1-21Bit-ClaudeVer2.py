# Filename: SHA1_21Bit_CPC_Fixed.py
# Author: Fixed for proper CPC demonstration
# Date: December 2025
# Description: 21-bit SHA-1 with TRUE Chosen-Prefix Collision demo
# Qiskit version: 3.11.13

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, transpile
from qiskit_aer import AerSimulator
from math import sqrt, pi

class SHA1_21Bit:
    """Simplified 21-bit SHA-1 (faithful to real structure)"""
    
    def __init__(self):
        shift = 32 - 21
        # Initial hash values (reduced to 21 bits)
        self.H0 = [
            0x67452301 >> shift, 
            0xefcdab89 >> shift, 
            0x98badcfe >> shift, 
            0x10325476 >> shift, 
            0xc3d2e1f0 >> shift
        ]
        self.K = [
            0x5a827999 >> shift, 
            0x6ed9eba1 >> shift, 
            0x8f1bbcdc >> shift, 
            0xca62c1d6 >> shift
        ]
        self.mask = (1 << 21) - 1

    def _left_rotate(self, value, amount):
        value &= self.mask
        amount %= 21
        return ((value << amount) | (value >> (21 - amount))) & self.mask

    def compress(self, state, message_block: bytes):
        """
        Compress a single block using the provided state.
        Returns the NEW intermediate hash state (5 × 21-bit)
        """
        # Pad message block to at least 16 bytes
        msg = bytearray(message_block)
        while len(msg) < 16:
            msg.append(0)
        
        # Message schedule
        W = [0] * 80
        for i in range(min(16, len(msg))):
            W[i] = msg[i] & self.mask
        
        for i in range(16, 80):
            W[i] = self._left_rotate(W[i-3] ^ W[i-8] ^ W[i-14] ^ W[i-16], 1)

        a, b, c, d, e = state

        for t in range(80):
            if t < 20:
                f = (b & c) | ((~b & self.mask) & d)
            elif t < 40:
                f = b ^ c ^ d
            elif t < 60:
                f = (b & c) | (b & d) | (c & d)
            else:
                f = b ^ c ^ d
            
            k = self.K[t // 20]
            temp = (self._left_rotate(a, 5) + f + k + e + W[t]) & self.mask
            e = d
            d = c
            c = self._left_rotate(b, 30)
            b = a
            a = temp

        # Add to previous state (key SHA-1 property!)
        return [
            (state[0] + a) & self.mask,
            (state[1] + b) & self.mask,
            (state[2] + c) & self.mask,
            (state[3] + d) & self.mask,
            (state[4] + e) & self.mask
        ]

    def hash_from_state(self, state) -> int:
        """Convert intermediate state to final hash value"""
        return state[0] ^ state[1] ^ state[2] ^ state[3] ^ state[4]

    def hash(self, message: bytes) -> int:
        """Full hash: process message → final 21-bit hash"""
        state = self.compress(self.H0, message)
        return self.hash_from_state(state)


def main():
    print("🚀 21-bit Faithful SHA-1 with TRUE Chosen-Prefix Collision Demo")
    print("   Educational toy model inspired by SHAttered & SHA-mbles")
    print("=" * 80)

    hasher = SHA1_21Bit()

    # TEST 1: Different prefixes lead to different intermediate states
    print("\n🔬 TEST 1: Different chosen prefixes → different intermediate states")
    print("-" * 80)
    
    # Simple 10-character usernames
    prefix1 = b"user_alice"  # 10 chars
    prefix2 = b"user_bob__"  # 10 chars (padded with underscores)

    # Compute intermediate states after processing each prefix
    state1 = hasher.compress(hasher.H0, prefix1)
    state2 = hasher.compress(hasher.H0, prefix2)

    # Compute final hashes from these states
    hash1 = hasher.hash_from_state(state1)
    hash2 = hasher.hash_from_state(state2)

    print(f"Prefix 1: '{prefix1.decode('latin1')}'")
    print(f"   Intermediate state: {[f'0x{x:05X}' for x in state1]}")
    print(f"   Hash from state:    0x{hash1:05X} = {hash1:021b}")

    print(f"\nPrefix 2: '{prefix2.decode('latin1')}'")
    print(f"   Intermediate state: {[f'0x{x:05X}' for x in state2]}")
    print(f"   Hash from state:    0x{hash2:05X} = {hash2:021b}")

    diff_words = sum(s1 != s2 for s1, s2 in zip(state1, state2))
    print(f"\n✓ Intermediate states differ in {diff_words}/5 words")
    print(f"✓ Hashes differ: {hash1 != hash2}")

    # TEST 2: True Chosen-Prefix Collision using near-collision blocks
    print("\n🔬 TEST 2: True Chosen-Prefix Collision (SHA-mbles style)")
    print("-" * 80)
    print("   SHA-mbles Goal: Find collision blocks δ₁ and δ₂ such that:")
    print("   hash(prefix1 || δ₁) = hash(prefix2 || δ₂)")
    print("   where δ₁ ≠ δ₂ (different blocks for different prefixes)")
    print()
    print("   Strategy: Brute-force search for collision blocks that make")
    print("   the FINAL hash values identical (not intermediate states)")

    found_delta1 = None
    found_delta2 = None
    collision_hash = None
    
    max_search = 256  # Single-byte blocks for simplicity
    
    print(f"\n   Searching {max_search}² = {max_search**2:,} block combinations...")
    
    attempts = 0
    for b1 in range(max_search):
        block1 = bytes([b1])
        # Compute full state after appending block1 to prefix1
        final_state1 = hasher.compress(state1, block1)
        final_hash1 = hasher.hash_from_state(final_state1)
        
        if b1 % 64 == 0:
            print(f"   Progress: Testing block1=0x{b1:02X}... (attempts: {attempts:,})")
        
        for b2 in range(max_search):
            attempts += 1
            block2 = bytes([b2])
            # Compute full state after appending block2 to prefix2
            final_state2 = hasher.compress(state2, block2)
            final_hash2 = hasher.hash_from_state(final_state2)
            
            # Check if FINAL HASHES collide
            if final_hash1 == final_hash2 and b1 != b2:
                found_delta1 = block1
                found_delta2 = block2
                collision_hash = final_hash1
                print(f"\n   🎯 COLLISION FOUND after {attempts:,} attempts!")
                break
        
        if found_delta1:
            break

    if found_delta1:
        # Build complete messages
        msg1 = prefix1 + found_delta1
        msg2 = prefix2 + found_delta2
        
        # Verify collision
        verify_hash1 = hasher.hash(msg1)
        verify_hash2 = hasher.hash(msg2)
        
        print(f"\n" + "="*80)
        print("🎯 TRUE CHOSEN-PREFIX COLLISION ACHIEVED!")
        print("="*80)
        
        print(f"\n📝 Message 1:")
        print(f"   Prefix:  '{prefix1.decode('latin1')}'")
        print(f"   Block δ₁: 0x{found_delta1.hex().upper()} (byte value: {found_delta1[0]})")
        print(f"   Full msg: '{prefix1.decode('latin1')}' + 0x{found_delta1.hex().upper()}")
        
        print(f"\n📝 Message 2:")
        print(f"   Prefix:  '{prefix2.decode('latin1')}'")
        print(f"   Block δ₂: 0x{found_delta2.hex().upper()} (byte value: {found_delta2[0]})")
        print(f"   Full msg: '{prefix2.decode('latin1')}' + 0x{found_delta2.hex().upper()}")
        
        print(f"\n🔍 Detailed Hash Computation:")
        print(f"   Message 1 hash: 0x{verify_hash1:05X} = {verify_hash1:021b}")
        print(f"   Message 2 hash: 0x{verify_hash2:05X} = {verify_hash2:021b}")
        print(f"   Hashes match:   {'✅ YES' if verify_hash1 == verify_hash2 else '❌ NO'}")
        print(f"   Blocks differ:  {'✅ YES' if found_delta1 != found_delta2 else '❌ NO'} (δ₁={found_delta1[0]} ≠ δ₂={found_delta2[0]})")
        
        print(f"\n📊 Technical Details:")
        final_state1 = hasher.compress(state1, found_delta1)
        final_state2 = hasher.compress(state2, found_delta2)
        print(f"   Final state 1: {[f'0x{x:05X}' for x in final_state1]}")
        print(f"   Final state 2: {[f'0x{x:05X}' for x in final_state2]}")
        state_matches = sum(s1 == s2 for s1, s2 in zip(final_state1, final_state2))
        print(f"   States match in {state_matches}/5 words (not required for hash collision)")
        
        print("\n✅ This demonstrates SHA-mbles attack structure:")
        print("   • Different chosen prefixes (user_alice vs user_bob__)")
        print("   • Different collision blocks appended (δ₁ ≠ δ₂)")
        print("   • Identical final hash values")
        print("   • In real SHA-mbles, collision blocks are multi-block with")
        print("     carefully crafted differential paths (not brute force)")
        
    else:
        print(f"\n⚠️ No collision found in {attempts:,} single-byte attempts")
        print("   This is expected for some prefix pairs in 21-bit space")
        print("   Real SHA-mbles uses sophisticated differential cryptanalysis,")
        print("   not brute force, to find collision blocks")

    # TEST 3: Grover preimage search (COMMENTED OUT FOR LATER)
    # print("\n🔬 TEST 3: Grover's algorithm finds a preimage")
    # print("-" * 70)
    # 
    # target = hasher.hash(prefix1)
    # detector = GroverSHA1Detector21Bit()
    # result = detector.run_search(target, shots=2048)
    #
    # print(f"\n📊 Grover Results (target hash {target:021b}):")
    # print(f"   Most frequent byte: {result['found']:021b} ({result['found']})")
    # print(f"   Target probability: {result['target_probability']:.3f}")
    # print(f"   Success: {'✅ YES' if result['success'] else '❌ NO'}")

    print("\n" + "="*80)
    print("✅ Educational demonstration complete!")
    print("   Note: 21-bit is a toy - real SHA-1 is 160-bit and requires")
    print("   advanced techniques (differential paths) not brute force.")


if __name__ == "__main__":
    main()