// A classical solver in C++ for the sample-based diagonalization examples.
//
// Reads measured bitstrings (one per line, as QWL writes a `.txt` file of
// samples), projects the open transverse-field Ising chain
//     H = -j * sum_i Z_i Z_{i+1}  -  h * sum_i X_i
// into the subspace they span, and prints the lowest eigenvalue as JSON.
//
// Build:  c++ -O2 -std=c++17 -o tfim_solver tfim_solver.cpp
// Run:    ./tfim_solver --bits=bits.txt --j=1.0 --h=0.7
//
// It uses nothing but the C++ standard library. A production workload would
// put an MPI eigensolver here; the workload file would not change.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

// Lowest eigenvalue of a dense symmetric matrix by cyclic Jacobi rotations.
static double lowest_eigenvalue(std::vector<double> a, std::size_t n) {
    auto at = [&](std::size_t r, std::size_t c) -> double& { return a[r * n + c]; };
    for (int sweep = 0; sweep < 100; ++sweep) {
        double off = 0.0;
        for (std::size_t p = 0; p < n; ++p)
            for (std::size_t q = p + 1; q < n; ++q) off += at(p, q) * at(p, q);
        if (off < 1e-26) break;
        for (std::size_t p = 0; p < n; ++p) {
            for (std::size_t q = p + 1; q < n; ++q) {
                if (std::fabs(at(p, q)) < 1e-300) continue;
                const double theta = (at(q, q) - at(p, p)) / (2.0 * at(p, q));
                const double t = (theta >= 0 ? 1.0 : -1.0) / (std::fabs(theta) + std::sqrt(theta * theta + 1.0));
                const double c = 1.0 / std::sqrt(t * t + 1.0), s = t * c;
                for (std::size_t k = 0; k < n; ++k) {  // rotate columns p and q
                    const double akp = at(k, p), akq = at(k, q);
                    at(k, p) = c * akp - s * akq;
                    at(k, q) = s * akp + c * akq;
                }
                for (std::size_t k = 0; k < n; ++k) {  // rotate rows p and q
                    const double apk = at(p, k), aqk = at(q, k);
                    at(p, k) = c * apk - s * aqk;
                    at(q, k) = s * apk + c * aqk;
                }
            }
        }
    }
    double lowest = at(0, 0);
    for (std::size_t i = 1; i < n; ++i) lowest = std::min(lowest, at(i, i));
    return lowest;
}

int main(int argc, char** argv) {
    std::string path;
    double j = 1.0, h = 0.7;
    for (int i = 1; i < argc; ++i) {  // accepts --name=value and --name value
        std::string key = argv[i], value;
        const auto eq = key.find('=');
        if (eq != std::string::npos) {
            value = key.substr(eq + 1);
            key = key.substr(0, eq);
        } else if (i + 1 < argc) {
            value = argv[++i];
        }
        if (key == "--bits") path = value;
        else if (key == "--j") j = std::atof(value.c_str());
        else if (key == "--h") h = std::atof(value.c_str());
    }
    std::ifstream in(path);
    if (!in) {
        std::cerr << "tfim_solver: cannot read '" << path << "'\n";
        return 2;
    }
    // A bitstring is written with qubit 0 on the right, as Qiskit prints it.
    std::vector<std::uint64_t> states;
    std::size_t sites = 0;
    for (std::string line; std::getline(in, line);) {
        if (line.empty()) continue;
        sites = line.size();
        std::uint64_t state = 0;
        for (std::size_t q = 0; q < sites; ++q)
            if (line[sites - 1 - q] == '1') state |= (std::uint64_t{1} << q);
        states.push_back(state);
    }
    std::sort(states.begin(), states.end());
    states.erase(std::unique(states.begin(), states.end()), states.end());
    const std::size_t n = states.size();
    if (n == 0) {
        std::cerr << "tfim_solver: no bitstrings in '" << path << "'\n";
        return 2;
    }

    std::vector<double> matrix(n * n, 0.0);
    for (std::size_t a = 0; a < n; ++a) {
        double diagonal = 0.0;
        for (std::size_t q = 0; q + 1 < sites; ++q) {
            const bool same = ((states[a] >> q) & 1) == ((states[a] >> (q + 1)) & 1);
            diagonal += same ? -j : j;
        }
        matrix[a * n + a] = diagonal;
        for (std::size_t q = 0; q < sites; ++q) {  // X_q connects states that differ in bit q
            const std::uint64_t flipped = states[a] ^ (std::uint64_t{1} << q);
            const auto it = std::lower_bound(states.begin(), states.end(), flipped);
            if (it != states.end() && *it == flipped) matrix[a * n + static_cast<std::size_t>(it - states.begin())] = -h;
        }
    }
    std::printf("{\"energy\": %.15g, \"dimension\": %zu, \"sites\": %zu, \"solver\": \"c++\"}\n",
                lowest_eigenvalue(matrix, n), n, sites);
    return 0;
}
