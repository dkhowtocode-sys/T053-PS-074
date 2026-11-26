# PS-074 Water and Sewerage Billing Engine — Architecture Decision Log (ADR)

**Project ID**: T053-PS-074  
**Domain**: Government / Utilities — Municipal Water & Sewerage  

---

## ADR-001: Monetary Representation via Python Standard Library Decimal

### Context
Municipal billing calculations involve percentage-based slabs, cess, multi-month interest calculations, and fractional kilolitre allocations. Using native IEEE 754 floating-point arithmetic introduces cumulative precision errors (e.g., `0.1 + 0.2 != 0.3`).

### Decision
All monetary values, tariff rates, consumption figures, and percentages must strictly utilize Python's `decimal.Decimal` with quantization to 2 decimal places using `ROUND_HALF_UP`. Floating-point values (`float`) are prohibited in the core business logic.

### Consequences
- Bit-accurate financial calculation matching government statutory auditing standards.
- Fully deterministic test assertions across all operating systems.

---

## ADR-002: Modular Monolith Architecture with SQLite and CSV Gateways

### Context
The specification requires a batch, command-file-driven system without GUI, operating on input CSVs and producing verified output CSVs, with planned persistent storage.

### Decision
Adopt a modular monolith architecture where domain engines (tariffs, consumption, anomalies, accounts, enforcement) are independent pure functions or decoupled services, orchestrated by an application pipeline. SQLite (`sqlite3` standard library) serves as the embedded relational store for multi-month state preservation, and dedicated CSV input/output adapters manage file ingestion and report generation.

### Consequences
- Zero external third-party dependencies required for baseline execution (Python 3.10+ standard library).
- Transactional consistency via SQLite ACID transactions.
- Effortless testing and deployment without containerization overhead.

---

## ADR-003: Strict FIFO Payment Allocation Hierarchy

### Context
When consumers make partial payments, utility accounting standards differ on whether payments offset current consumption, historical arrears, or penalties first.

### Decision
Enforce statutory municipal FIFO priority:
1. Penalties & Fines
2. Delayed Payment Interest
3. Oldest Principal Arrears (FIFO by invoice period)
4. Current Cycle Charges
5. Unallocated balance retained as `advance_credit`

### Consequences
- Accords with municipal utility accounting laws where regulatory penalties and accrued government interest cannot be evaded while settling regular volumetric charges.
- Transparent collection reporting in `collections.csv`.

---

## ADR-004: Three-Stage Anomaly Resolution with Historical Reconciliation

### Context
Meters frequently experience mechanical lockouts (`DOOR_LOCKED`), mechanical failure (`STUCK`), tampering (`TAMPER_SEAL_BROKEN`), or dial reversals (`REVERSED`). A key challenge is managing billing when actual physical readings resume after months of estimations.

### Decision
Implement:
1. **Immediate Cycle Treatment**: Detect anomaly and bill on 3-month moving average of normal cycles (or category benchmark if new).
2. **Anomaly Register Tracking**: Keep an open anomaly case in `anomaly_register.csv`.
3. **Reconciliation Cycle**: When an actual reading is subsequently recorded, compute total true consumption across the entire estimated span:
   $$\Delta = (R_{\text{actual}} - R_{\text{last\_normal}}) - \sum \text{Estimated Consumptions}$$
   Apply $\Delta$ as a reconciling adjustment (debit or credit) on the current invoice, accompanied by an audit trail entry.

### Consequences
- Prevents consumer overbilling or utility revenue loss over multi-month lockout periods.
- Full auditability in compliance with utility regulatory bodies.

---

## ADR-005: Apartment Complex Equi-Slab Multiplier

### Context
Apartment buildings often have a single bulk master meter serving 50 or 100 individual families. If billed on standard domestic single-dwelling slabs, the entire consumption immediately falls into the highest penal slab (>50 kL @ ₹45/kL), creating an unfair penalty for apartment residents.

### Decision
The system multiplies the tier slab boundaries by the connection's `flat_count` attribute before evaluating volumetric charges:
$$\text{Effective Tier Boundary}_k = \text{Tier}_k \times \text{flat\_count}$$

### Consequences
- High fairness for group housing societies without requiring thousands of individual municipal master meters.
- Accords with standard state water board policies (e.g. BWSSB, DJB).

---

## ADR-006: Supply Enforcement Three-State Machine

### Context
Utilities must balance revenue recovery with essential human rights to water. Instant shutoff is legally problematic, while inaction leads to compounding bad debt.

### Decision
Implement a 3-tier progressive state machine:
1. `ACTIVE`: Standard supply.
2. `RESTRICTED`: Triggered when arrears $\ge$ ₹2,000 or unpaid for $\ge 2$ months. A flow restrictor notice is issued (limiting flow to subsistence levels).
3. `DISCONNECTED`: Triggered when arrears $\ge$ ₹5,000, or 30 days elapse on restriction, or tampering is detected. Complete supply disconnection.
4. `RECONNECTION`: Permitted only upon full clearance of dues plus reconnection fee or administrative executive override (`FORCE_RECONNECT`).

### Consequences
- Legally compliant, gradual enforcement escalation with clear audit documentation in `enforcement.csv`.

