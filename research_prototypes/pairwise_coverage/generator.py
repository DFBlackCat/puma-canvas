"""Deterministic constrained pairwise (t=2) covering-array generator.

Pure Python standard library implementation designed as an isolated research
prototype. Models arbitrary discrete dimensions plus explicit forbidden
constraints (unary, binary, and higher-order predicates), computes the exact
feasible pair universe (excluding both directly forbidden pairs and pairs that
cannot be extended to any valid full assignment), builds a compact covering
array via a deterministic AETG-style greedy set-cover with backtracking
feasibility checks, and verifies 100% valid-pair coverage with zero violations.

All terminology follows British English conventions.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import json
import math
from pathlib import Path
import random
import time
from typing import Any, Callable, Mapping, Sequence

Pair = tuple[str, Any, str, Any]
IndexedPair = tuple[int, int, int, int]
ConstraintPredicate = Callable[[Mapping[str, Any]], bool]


@dataclass(frozen=True)
class Dimension:
    """Discrete parameter dimension with a non-empty, unique value domain."""

    name: str
    values: tuple[Any, ...]

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Dimension name must be non-empty.")
        vals = tuple(self.values)
        if not vals:
            raise ValueError(f"Dimension '{self.name}' must have at least one value.")
        seen: list[Any] = []
        for value in vals:
            if any(type(value) is type(existing) and value == existing for existing in seen):
                raise ValueError(
                    f"Dimension '{self.name}' contains duplicate value {value!r}."
                )
            seen.append(value)
        object.__setattr__(self, "values", vals)


@dataclass(frozen=True)
class Constraint:
    """Explicit forbidden predicate over one or more dimensions.

    ``predicate(assignment)`` returns ``True`` when the supplied partial or full
    assignment *violates* the constraint (i.e. is forbidden). When ``dimensions``
    is provided, the engine evaluates the predicate eagerly as soon as every
    named dimension is assigned.
    """

    name: str
    dimensions: tuple[str, ...]
    predicate: ConstraintPredicate
    description: str = ""

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Constraint name must be non-empty.")
        dims = tuple(self.dimensions)
        if not dims:
            raise ValueError(
                f"Constraint '{self.name}' must specify at least one dimension."
            )
        if len(set(dims)) != len(dims):
            raise ValueError(
                f"Constraint '{self.name}' lists duplicate dimensions: {dims!r}."
            )
        object.__setattr__(self, "dimensions", dims)

    def is_violated(self, assignment: Mapping[str, Any]) -> bool:
        """Return ``True`` when all scoped dimensions are present and forbidden."""
        if not all(dim in assignment for dim in self.dimensions):
            return False
        return bool(self.predicate(assignment))


def forbid_combination(
    name: str,
    description: str = "",
    **conditions: Any,
) -> Constraint:
    """Create a constraint forbidding an exact combination of dimension values."""
    if not conditions:
        raise ValueError(f"Constraint '{name}' requires at least one condition.")
    frozen = dict(conditions)
    dims = tuple(frozen.keys())

    def _matches_forbidden(assignment: Mapping[str, Any]) -> bool:
        return all(
            type(assignment[k]) is type(v) and assignment[k] == v
            for k, v in frozen.items()
        )

    return Constraint(
        name=name,
        dimensions=dims,
        predicate=_matches_forbidden,
        description=description
        or "Forbid " + " & ".join(f"{k}={v!r}" for k, v in frozen.items()),
    )


def require_value_if(
    name: str,
    condition: Mapping[str, Any],
    target_dim: str,
    allowed_values: Sequence[Any],
    description: str = "",
) -> Constraint:
    """Create a constraint requiring ``target_dim`` to lie in ``allowed_values``.

    Triggers whenever every key/value in ``condition`` holds.
    """
    if not condition:
        raise ValueError(f"Constraint '{name}' requires a non-empty condition.")
    if target_dim in condition:
        raise ValueError(
            f"Constraint '{name}' target '{target_dim}' must not appear in condition."
        )
    allowed = tuple(allowed_values)
    frozen_cond = dict(condition)
    dims = tuple(frozen_cond.keys()) + (target_dim,)

    def _violated(assignment: Mapping[str, Any]) -> bool:
        if not all(
            type(assignment[k]) is type(v) and assignment[k] == v
            for k, v in frozen_cond.items()
        ):
            return False
        candidate = assignment[target_dim]
        return not any(type(candidate) is type(a) and candidate == a for a in allowed)

    return Constraint(
        name=name,
        dimensions=dims,
        predicate=_violated,
        description=description
        or (
            "When "
            + " & ".join(f"{k}={v!r}" for k, v in frozen_cond.items())
            + f", require {target_dim} in {list(allowed)!r}"
        ),
    )


@dataclass(frozen=True)
class PairUniverse:
    """Exact partition of all value pairs into valid vs impossible pairs."""

    total_raw_pairs: int
    valid_pairs: tuple[IndexedPair, ...]
    excluded_pairs: tuple[IndexedPair, ...]


@dataclass(frozen=True)
class VerificationReport:
    """Independent verification result for a candidate covering array."""

    passed: bool
    row_count: int
    total_valid_pairs: int
    covered_valid_pairs: int
    missing_pairs: tuple[Pair, ...]
    excluded_impossible_pairs: int
    constraint_violations: tuple[tuple[int, str], ...]
    invalid_domain_errors: tuple[tuple[int, str, Any], ...]
    unknown_dimension_errors: tuple[tuple[int, str], ...]
    missing_dimension_errors: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class CoveringArrayResult:
    """Complete result bundle returned by :func:`generate_pairwise_covering_array`."""

    rows: tuple[dict[str, Any], ...]
    dimensions: tuple[Dimension, ...]
    constraints: tuple[Constraint, ...]
    seed: int
    cartesian_size: int
    total_raw_pairs: int
    excluded_impossible_pairs: int
    total_valid_pairs: int
    covered_pairs: int
    constraint_violations: int
    compression_ratio: float
    runtime_ms: float
    algorithm: str
    verification: VerificationReport

    def to_summary_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable summary of metrics and verification status."""
        return {
            "algorithm": self.algorithm,
            "seed": self.seed,
            "dimension_count": len(self.dimensions),
            "constraint_count": len(self.constraints),
            "cartesian_size": self.cartesian_size,
            "row_count": len(self.rows),
            "compression_ratio": round(self.compression_ratio, 2),
            "total_raw_pairs": self.total_raw_pairs,
            "excluded_impossible_pairs": self.excluded_impossible_pairs,
            "total_valid_pairs": self.total_valid_pairs,
            "covered_pairs": self.covered_pairs,
            "missing_pair_count": len(self.verification.missing_pairs),
            "constraint_violations": self.constraint_violations,
            "runtime_ms": round(self.runtime_ms, 3),
            "verification_passed": self.verification.passed,
        }


def _value_index(dim: Dimension, value: Any) -> int | None:
    for idx, candidate in enumerate(dim.values):
        if type(candidate) is type(value) and candidate == value:
            return idx
    return None


def _validate_spec(
    dimensions: Sequence[Dimension],
    constraints: Sequence[Constraint],
) -> tuple[tuple[Dimension, ...], tuple[Constraint, ...], dict[str, int]]:
    dims = tuple(dimensions)
    if len(dims) < 2:
        raise ValueError("Pairwise generation requires at least two dimensions.")
    dim_index: dict[str, int] = {}
    for idx, dim in enumerate(dims):
        if dim.name in dim_index:
            raise ValueError(f"Duplicate dimension name: '{dim.name}'.")
        dim_index[dim.name] = idx
    cons = tuple(constraints)
    seen_cons: set[str] = set()
    for constraint in cons:
        if constraint.name in seen_cons:
            raise ValueError(f"Duplicate constraint name: '{constraint.name}'.")
        seen_cons.add(constraint.name)
        for dim_name in constraint.dimensions:
            if dim_name not in dim_index:
                raise ValueError(
                    f"Constraint '{constraint.name}' references unknown dimension "
                    f"'{dim_name}'."
                )
    return dims, cons, dim_index


class _CompiledModel:
    """Indexed representation of dimensions and constraints for fast solving."""

    def __init__(
        self,
        dimensions: tuple[Dimension, ...],
        constraints: tuple[Constraint, ...],
        dim_index: dict[str, int],
    ) -> None:
        self.dimensions = dimensions
        self.constraints = constraints
        self.dim_index = dim_index
        self.n_dims = len(dimensions)
        self.domain_sizes = [len(d.values) for d in dimensions]

        # Bitmask of allowed value indices per dimension (after unary constraints).
        self.unary_allowed: list[int] = [
            (1 << size) - 1 for size in self.domain_sizes
        ]
        # binary_bans[i][vi][j] = bitmask of forbidden value indices for dim j.
        self.binary_bans: list[list[dict[int, int]]] = [
            [{} for _ in range(size)] for size in self.domain_sizes
        ]
        # Higher-order constraints (arity >= 3) stored as (scope_indices, constraint).
        self.higher_order: list[tuple[tuple[int, ...], Constraint]] = []
        self.higher_by_dim: list[list[int]] = [[] for _ in range(self.n_dims)]

        self._compile_constraints()

    def _compile_constraints(self) -> None:
        for constraint in self.constraints:
            scope = tuple(self.dim_index[name] for name in constraint.dimensions)
            arity = len(scope)
            if arity == 1:
                i = scope[0]
                dim = self.dimensions[i]
                for vi, val in enumerate(dim.values):
                    if constraint.predicate({dim.name: val}):
                        self.unary_allowed[i] &= ~(1 << vi)
            elif arity == 2:
                i, j = scope
                dim_i = self.dimensions[i]
                dim_j = self.dimensions[j]
                for vi, val_i in enumerate(dim_i.values):
                    if not (self.unary_allowed[i] & (1 << vi)):
                        continue
                    for vj, val_j in enumerate(dim_j.values):
                        if not (self.unary_allowed[j] & (1 << vj)):
                            continue
                        if constraint.predicate({dim_i.name: val_i, dim_j.name: val_j}):
                            self.binary_bans[i][vi][j] = (
                                self.binary_bans[i][vi].get(j, 0) | (1 << vj)
                            )
                            self.binary_bans[j][vj][i] = (
                                self.binary_bans[j][vj].get(i, 0) | (1 << vi)
                            )
            else:
                h_idx = len(self.higher_order)
                self.higher_order.append((scope, constraint))
                for d_idx in scope:
                    self.higher_by_dim[d_idx].append(h_idx)

    def has_empty_unary_domain(self) -> bool:
        return any(mask == 0 for mask in self.unary_allowed)

    def _higher_order_violated_on_dim(
        self,
        assignment: list[int],
        dim_i: int,
    ) -> bool:
        for h_idx in self.higher_by_dim[dim_i]:
            scope, constraint = self.higher_order[h_idx]
            if all(assignment[d] != -1 for d in scope):
                partial = {
                    self.dimensions[d].name: self.dimensions[d].values[assignment[d]]
                    for d in scope
                }
                if constraint.predicate(partial):
                    return True
        return False

    def allowed_mask_for_dim(
        self,
        assignment: list[int],
        dim_i: int,
    ) -> int:
        """Return bitmask of values for ``dim_i`` consistent with assigned dims."""
        mask = self.unary_allowed[dim_i]
        if mask == 0:
            return 0
        for other, val_other in enumerate(assignment):
            if val_other == -1 or other == dim_i:
                continue
            ban = self.binary_bans[other][val_other].get(dim_i, 0)
            mask &= ~ban
            if mask == 0:
                return 0
        if self.higher_by_dim[dim_i]:
            survivors = 0
            temp = mask
            while temp:
                lsb = temp & -temp
                vi = lsb.bit_length() - 1
                temp ^= lsb
                assignment[dim_i] = vi
                if not self._higher_order_violated_on_dim(assignment, dim_i):
                    survivors |= lsb
            assignment[dim_i] = -1
            return survivors
        return mask

    def is_extendable(self, initial_assignment: Sequence[int]) -> bool:
        """Check whether a partial indexed assignment has at least one valid completion."""
        if self.has_empty_unary_domain():
            return False
        assignment = list(initial_assignment)
        domains = list(self.unary_allowed)

        # Verify assigned variables against unary, binary, and higher-order rules.
        for i, vi in enumerate(assignment):
            if vi == -1:
                continue
            if not (self.unary_allowed[i] & (1 << vi)):
                return False
            domains[i] = 1 << vi
            for j, ban_mask in self.binary_bans[i][vi].items():
                if assignment[j] != -1 and (ban_mask & (1 << assignment[j])):
                    return False
                domains[j] &= ~ban_mask
                if domains[j] == 0:
                    return False
        for scope, constraint in self.higher_order:
            if all(assignment[d] != -1 for d in scope):
                partial = {
                    self.dimensions[d].name: self.dimensions[d].values[assignment[d]]
                    for d in scope
                }
                if constraint.predicate(partial):
                    return False

        return self._dfs_extend(assignment, domains)

    def _dfs_extend(self, assignment: list[int], domains: list[int]) -> bool:
        # Select unassigned dimension with minimum remaining values (MRV).
        best_dim = -1
        best_count = 1_000_000
        for d in range(self.n_dims):
            if assignment[d] != -1:
                continue
            count = domains[d].bit_count()
            if count == 0:
                return False
            if count < best_count:
                best_count = count
                best_dim = d
                if count == 1:
                    break
        if best_dim == -1:
            return True

        mask = domains[best_dim]
        while mask:
            lsb = mask & -mask
            vi = lsb.bit_length() - 1
            mask ^= lsb

            assignment[best_dim] = vi
            if self._higher_order_violated_on_dim(assignment, best_dim):
                assignment[best_dim] = -1
                continue

            next_domains = list(domains)
            next_domains[best_dim] = lsb
            feasible = True
            for other, ban_mask in self.binary_bans[best_dim][vi].items():
                if assignment[other] == -1:
                    new_mask = next_domains[other] & ~ban_mask
                    if new_mask == 0:
                        feasible = False
                        break
                    next_domains[other] = new_mask
            if feasible and self._dfs_extend(assignment, next_domains):
                return True
            assignment[best_dim] = -1
        return False


def compute_cartesian_size(dimensions: Sequence[Dimension]) -> int:
    """Return the exact unconstrained Cartesian product size across dimensions."""
    if not dimensions:
        return 0
    return math.prod(len(dim.values) for dim in dimensions)


def _compute_pair_universe_compiled(model: _CompiledModel) -> PairUniverse:
    valid_pairs: list[IndexedPair] = []
    excluded_pairs: list[IndexedPair] = []
    witnessed: set[IndexedPair] = set()
    n = model.n_dims
    total_raw = 0

    for i in range(n):
        size_i = model.domain_sizes[i]
        for j in range(i + 1, n):
            size_j = model.domain_sizes[j]
            total_raw += size_i * size_j
            for vi in range(size_i):
                unary_i_ok = bool(model.unary_allowed[i] & (1 << vi))
                bans_j = model.binary_bans[i][vi].get(j, 0)
                for vj in range(size_j):
                    pair = (i, vi, j, vj)
                    if not unary_i_ok or not (model.unary_allowed[j] & (1 << vj)):
                        excluded_pairs.append(pair)
                        continue
                    if bans_j & (1 << vj):
                        excluded_pairs.append(pair)
                        continue
                    if pair in witnessed:
                        valid_pairs.append(pair)
                        continue
                    partial = [-1] * n
                    partial[i] = vi
                    partial[j] = vj
                    if _find_and_record_witness(model, partial, witnessed):
                        valid_pairs.append(pair)
                    else:
                        excluded_pairs.append(pair)
    return PairUniverse(
        total_raw_pairs=total_raw,
        valid_pairs=tuple(valid_pairs),
        excluded_pairs=tuple(excluded_pairs),
    )


def _find_and_record_witness(
    model: _CompiledModel,
    partial: list[int],
    witnessed: set[IndexedPair],
) -> bool:
    """Check extendability; on success cache every pair implied by the witness row."""
    if model.has_empty_unary_domain():
        return False
    assignment = list(partial)
    domains = list(model.unary_allowed)
    for i, vi in enumerate(assignment):
        if vi == -1:
            continue
        domains[i] = 1 << vi
        for j, ban_mask in model.binary_bans[i][vi].items():
            if assignment[j] != -1 and (ban_mask & (1 << assignment[j])):
                return False
            domains[j] &= ~ban_mask
            if domains[j] == 0:
                return False
    if not model._dfs_extend(assignment, domains):
        return False
    # Record every pair present in the valid full witness assignment.
    n = model.n_dims
    for a in range(n):
        va = assignment[a]
        for b in range(a + 1, n):
            witnessed.add((a, va, b, assignment[b]))
    return True


def compute_valid_pair_universe(
    dimensions: Sequence[Dimension],
    constraints: Sequence[Constraint] = (),
) -> PairUniverse:
    """Compute the exact set of valid and impossible pairs under ``constraints``."""
    dims, cons, dim_index = _validate_spec(dimensions, constraints)
    model = _CompiledModel(dims, cons, dim_index)
    return _compute_pair_universe_compiled(model)


def _row_pairs_indexed(row: Sequence[int]) -> list[IndexedPair]:
    pairs: list[IndexedPair] = []
    n = len(row)
    for i in range(n):
        vi = row[i]
        for j in range(i + 1, n):
            pairs.append((i, vi, j, row[j]))
    return pairs


def _verify_internal(
    rows: Sequence[Mapping[str, Any]],
    model: _CompiledModel,
    universe: PairUniverse,
) -> VerificationReport:
    dims = model.dimensions
    dim_names = {d.name for d in dims}

    unknown_dim_errors: list[tuple[int, str]] = []
    missing_dim_errors: list[tuple[int, str]] = []
    invalid_domain_errors: list[tuple[int, str, Any]] = []
    constraint_violations: list[tuple[int, str]] = []
    covered_valid: set[IndexedPair] = set()
    valid_set = set(universe.valid_pairs)

    for row_idx, row in enumerate(rows):
        row_keys = set(row.keys())
        for extra in sorted(row_keys - dim_names):
            unknown_dim_errors.append((row_idx, extra))
        row_missing = False
        for dim in dims:
            if dim.name not in row:
                missing_dim_errors.append((row_idx, dim.name))
                row_missing = True
        indexed: list[int] = [-1] * model.n_dims
        row_domain_bad = False
        for d_idx, dim in enumerate(dims):
            if dim.name not in row:
                continue
            v_idx = _value_index(dim, row[dim.name])
            if v_idx is None:
                invalid_domain_errors.append((row_idx, dim.name, row[dim.name]))
                row_domain_bad = True
            else:
                indexed[d_idx] = v_idx

        for constraint in model.constraints:
            if constraint.is_violated(row):
                constraint_violations.append((row_idx, constraint.name))

        if not row_missing and not row_domain_bad:
            for pair in _row_pairs_indexed(indexed):
                if pair in valid_set:
                    covered_valid.add(pair)

    missing_pairs: list[Pair] = []
    for i, vi, j, vj in universe.valid_pairs:
        if (i, vi, j, vj) not in covered_valid:
            missing_pairs.append(
                (dims[i].name, dims[i].values[vi], dims[j].name, dims[j].values[vj])
            )

    passed = (
        not missing_pairs
        and not constraint_violations
        and not invalid_domain_errors
        and not unknown_dim_errors
        and not missing_dim_errors
    )
    return VerificationReport(
        passed=passed,
        row_count=len(rows),
        total_valid_pairs=len(universe.valid_pairs),
        covered_valid_pairs=len(covered_valid),
        missing_pairs=tuple(missing_pairs),
        excluded_impossible_pairs=len(universe.excluded_pairs),
        constraint_violations=tuple(constraint_violations),
        invalid_domain_errors=tuple(invalid_domain_errors),
        unknown_dimension_errors=tuple(unknown_dim_errors),
        missing_dimension_errors=tuple(missing_dim_errors),
    )


def verify_covering_array(
    rows: Sequence[Mapping[str, Any]],
    dimensions: Sequence[Dimension],
    constraints: Sequence[Constraint] = (),
) -> VerificationReport:
    """Independently verify 100% valid-pair coverage and zero constraint violations."""
    dims, cons, dim_index = _validate_spec(dimensions, constraints)
    model = _CompiledModel(dims, cons, dim_index)
    universe = _compute_pair_universe_compiled(model)
    return _verify_internal(rows, model, universe)


def _compact_rows(rows: list[list[int]], valid_set: set[IndexedPair]) -> list[list[int]]:
    """Remove redundant rows while preserving exact valid-pair coverage."""
    pair_counts: dict[IndexedPair, int] = {}
    row_pair_lists: list[list[IndexedPair]] = []
    for row in rows:
        covered = [p for p in _row_pairs_indexed(row) if p in valid_set]
        row_pair_lists.append(covered)
        for pair in covered:
            pair_counts[pair] = pair_counts.get(pair, 0) + 1

    keep = [True] * len(rows)
    # Remove from the end first (later rows tend to cover fewer unique pairs).
    for idx in range(len(rows) - 1, -1, -1):
        covered = row_pair_lists[idx]
        if all(pair_counts[pair] >= 2 for pair in covered):
            keep[idx] = False
            for pair in covered:
                pair_counts[pair] -= 1
    return [row for row, flag in zip(rows, keep) if flag]


def _pick_seed_pair(
    uncovered: set[IndexedPair],
    dim_uncovered_counts: list[int],
    val_uncovered_counts: list[list[int]],
    rng: random.Random,
) -> IndexedPair:
    best_score = -1
    tied: list[IndexedPair] = []
    for pair in uncovered:
        i, vi, j, vj = pair
        score = (
            dim_uncovered_counts[i]
            + dim_uncovered_counts[j]
            + val_uncovered_counts[i][vi]
            + val_uncovered_counts[j][vj]
        )
        if score > best_score:
            best_score = score
            tied = [pair]
        elif score == best_score:
            tied.append(pair)
    tied.sort()
    return rng.choice(tied)


def _build_candidate_row(
    model: _CompiledModel,
    seed_pair: IndexedPair,
    uncovered_adj: list[list[dict[int, set[int]]]],
    rng: random.Random,
) -> tuple[list[int], int]:
    """Greedily complete one feasible row starting from ``seed_pair``."""
    n = model.n_dims
    i0, v0, j0, v1 = seed_pair
    assignment = [-1] * n
    assignment[i0] = v0
    assignment[j0] = v1
    remaining = [d for d in range(n) if d != i0 and d != j0]
    rng.shuffle(remaining)

    # Maintain gain count against already assigned dimensions.
    gained = 1  # seed_pair itself is guaranteed uncovered
    assigned_dims = [i0, j0]

    for dim_i in remaining:
        allowed_mask = model.allowed_mask_for_dim(assignment, dim_i)
        scored: list[tuple[int, int]] = []
        temp = allowed_mask
        while temp:
            lsb = temp & -temp
            vi = lsb.bit_length() - 1
            temp ^= lsb
            gain = 0
            adj_map = uncovered_adj[dim_i][vi]
            for other in assigned_dims:
                vals = adj_map.get(other)
                if vals and assignment[other] in vals:
                    gain += 1
            scored.append((gain, vi))

        # Order candidates by highest uncovered-pair gain (random tie-break).
        rng.shuffle(scored)
        scored.sort(key=lambda item: item[0], reverse=True)

        chosen_val = -1
        chosen_gain = 0
        # Fast path: if there is only one surviving value or no constraints touch
        # remaining variables, avoid unnecessary deep search.
        has_higher = bool(model.higher_order)
        for gain, vi in scored:
            assignment[dim_i] = vi
            if not has_higher and len(scored) == 1:
                chosen_val = vi
                chosen_gain = gain
                break
            if model.is_extendable(assignment):
                chosen_val = vi
                chosen_gain = gain
                break
            assignment[dim_i] = -1

        if chosen_val == -1:
            raise RuntimeError(
                f"Invariant violation: partial assignment for dim '{model.dimensions[dim_i].name}' "
                "became unextendable despite inductive feasibility check."
            )
        assignment[dim_i] = chosen_val
        assigned_dims.append(dim_i)
        gained += chosen_gain

    return assignment, gained


def generate_pairwise_covering_array(
    dimensions: Sequence[Dimension],
    constraints: Sequence[Constraint] = (),
    *,
    seed: int = 42,
    candidates_per_row: int = 24,
    compact: bool = True,
) -> CoveringArrayResult:
    """Generate a deterministic constrained pairwise (t=2) covering array.

    Uses a seeded AETG-style greedy set-cover with forward-checking DFS
    feasibility guards and optional redundant-row compaction. Raises
    ``ValueError`` if the constraint system leaves zero valid full assignments.
    """
    if candidates_per_row < 1:
        raise ValueError("candidates_per_row must be at least 1.")

    start = time.perf_counter()
    dims, cons, dim_index = _validate_spec(dimensions, constraints)
    model = _CompiledModel(dims, cons, dim_index)
    cartesian_size = compute_cartesian_size(dims)

    universe = _compute_pair_universe_compiled(model)
    if not universe.valid_pairs:
        if model.is_extendable([-1] * model.n_dims):
            raise ValueError("Constraint system yielded zero valid pairs.")
        raise ValueError(
            "Constraint system is unsatisfiable: no valid full assignment exists."
        )

    rng = random.Random(seed)
    valid_set = set(universe.valid_pairs)
    uncovered: set[IndexedPair] = set(universe.valid_pairs)

    # Adjacency lookup for O(assigned_dims) gain scoring inside candidate rows.
    uncovered_adj: list[list[dict[int, set[int]]]] = [
        [{} for _ in range(size)] for size in model.domain_sizes
    ]
    dim_uncovered_counts = [0] * model.n_dims
    val_uncovered_counts = [[0] * size for size in model.domain_sizes]

    for i, vi, j, vj in uncovered:
        uncovered_adj[i][vi].setdefault(j, set()).add(vj)
        uncovered_adj[j][vj].setdefault(i, set()).add(vi)
        dim_uncovered_counts[i] += 1
        dim_uncovered_counts[j] += 1
        val_uncovered_counts[i][vi] += 1
        val_uncovered_counts[j][vj] += 1

    rows_indexed: list[list[int]] = []
    while uncovered:
        seed_pair = _pick_seed_pair(
            uncovered, dim_uncovered_counts, val_uncovered_counts, rng
        )
        best_row: list[int] | None = None
        best_gain = -1
        for _ in range(candidates_per_row):
            cand_row, cand_gain = _build_candidate_row(
                model, seed_pair, uncovered_adj, rng
            )
            if cand_gain > best_gain:
                best_gain = cand_gain
                best_row = cand_row
        assert best_row is not None
        rows_indexed.append(best_row)

        for pair in _row_pairs_indexed(best_row):
            if pair in uncovered:
                uncovered.remove(pair)
                i, vi, j, vj = pair
                uncovered_adj[i][vi][j].remove(vj)
                uncovered_adj[j][vj][i].remove(vi)
                dim_uncovered_counts[i] -= 1
                dim_uncovered_counts[j] -= 1
                val_uncovered_counts[i][vi] -= 1
                val_uncovered_counts[j][vj] -= 1

    if compact:
        rows_indexed = _compact_rows(rows_indexed, valid_set)

    rows = tuple(
        {dims[d].name: dims[d].values[val_idx] for d, val_idx in enumerate(row)}
        for row in rows_indexed
    )
    verification = _verify_internal(rows, model, universe)
    runtime_ms = (time.perf_counter() - start) * 1000.0
    compression_ratio = (cartesian_size / len(rows)) if rows else 0.0

    return CoveringArrayResult(
        rows=rows,
        dimensions=dims,
        constraints=cons,
        seed=seed,
        cartesian_size=cartesian_size,
        total_raw_pairs=universe.total_raw_pairs,
        excluded_impossible_pairs=len(universe.excluded_pairs),
        total_valid_pairs=len(universe.valid_pairs),
        covered_pairs=verification.covered_valid_pairs,
        constraint_violations=len(verification.constraint_violations),
        compression_ratio=compression_ratio,
        runtime_ms=runtime_ms,
        algorithm=f"seeded-aetg-mrv (candidates={candidates_per_row}, compact={compact})",
        verification=verification,
    )


def export_rows_json(
    result: CoveringArrayResult,
    path: str | Path | None = None,
) -> str:
    """Serialise the covering array and summary metadata to formatted JSON."""
    payload = {
        "summary": result.to_summary_dict(),
        "dimensions": [
            {"name": dim.name, "values": list(dim.values)} for dim in result.dimensions
        ],
        "constraints": [
            {
                "name": con.name,
                "dimensions": list(con.dimensions),
                "description": con.description,
            }
            for con in result.constraints
        ],
        "rows": list(result.rows),
    }
    text = json.dumps(payload, indent=2) + "\n"
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text


def export_rows_csv(
    result: CoveringArrayResult,
    path: str | Path | None = None,
) -> str:
    """Serialise covering-array rows to RFC 4180 CSV text (and optional file)."""
    buffer = io.StringIO()
    fieldnames = [dim.name for dim in result.dimensions]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in result.rows:
        writer.writerow(row)
    text = buffer.getvalue()
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text
