# PS-074 Water and Sewerage Billing Engine — Business Rules Specification

**Project ID**: T053-PS-074  
**Domain**: Government / Utilities — Water and Sewerage  
**Standard**: BR-XX Business Rule Identifier Convention  
**Status**: APPROVED / BASELINED  

---

## 1. Connection Management Rules

### [BR-01] Connection Identity & Integrity
- Every water connection registered in the system must possess a unique alphanumeric identifier formatted as `CONN-[0-9]{4,6}` (e.g. `CONN-1001`).
- The connection record must specify `consumer_name`, `category`, `pipe_size_mm`, `sewerage_available`, `borewell_present`, `rainwater_harvesting`, `flat_count`, `contract_demand_kl`, `registration_date`, and `status`.

### [BR-02] Consumer Categories
The system supports four distinct consumer categories:
1. `DOMESTIC`: Individual residential premises and apartments.
2. `NON_DOMESTIC`: Commercial establishments, offices, hotels, private hospitals, and educational institutions.
3. `INDUSTRIAL`: Manufacturing units, processing plants, and factories.
4. `BULK`: Gated communities, universities, defense cantonments, or special economic zones operating under contractual quota agreements.

### [BR-03] Pipe Sizes and Fixed Minimum Capacity
- Standard nominal pipe sizes supported:
  - `15mm` (1/2 inch)
  - `20mm` (3/4 inch)
  - `25mm` (1 inch)
  - `40mm` (1.5 inches)
  - `50mm` (2 inches)
- Pipe diameter governs fixed minimum charges and meter service fees regardless of actual consumption.

### [BR-04] Apartment Sub-Metering & Multi-Family Scaling
- For `DOMESTIC` connections representing multi-unit apartments (`flat_count` > 1):
  - The consumption slab boundaries are multiplied by `flat_count` before calculating volumetric charges.
  - *Formula*: Effective Tier Boundary = $\text{Standard Tier Boundary} \times \text{flat\_count}$.
  - This ensures that a 20-flat apartment complex consuming 200 kL is billed at the equitable per-flat tier rate (10 kL/flat) rather than penalizing all units in the highest punitive tier.

### [BR-05] Bulk Contractual Demand Quotas
- `BULK` connections must define a monthly contractual volume: `contract_demand_kl`.
- Consumption within the contractual limit is billed at the standard bulk tariff.
- Any consumption exceeding `contract_demand_kl` is flagged as excess draw and billed at a 2.0x penal rate.

---

## 2. Meter Reading & Consumption Rules

### [BR-06] Chronological Reading Ingestion
- Meter readings are submitted per billing period (`YYYY-MM`).
- Readings for a connection must be processed in chronological order.
- Each reading contains `current_reading`, `reading_date`, and optional `anomaly_type` / `remarks`.

### [BR-07] Normal Consumption Calculation
- For valid, non-anomalous readings:
  $$\text{Consumption (kL)} = \text{Current Reading} - \text{Previous Reading}$$
- Consumption cannot be negative. If `Current Reading` < `Previous Reading`, it triggers either Dial Rollover ([BR-08]) or Reversed Meter Anomaly ([BR-16]).

### [BR-08] Meter Dial Rollover Handling
- If a meter reaches its maximum mechanical capacity (e.g. 99,999 kL) and rolls over to 0:
  - If explicitly flagged or confirmed by dial limit $D_{\max} = 100,000$:
    $$\text{Consumption} = (D_{\max} - \text{Previous Reading}) + \text{Current Reading}$$
  - Without rollover confirmation, a drop in reading is classified as `REVERSED`.

### [BR-09] In-Cycle Meter Replacement Calculation
- When a meter is replaced during a billing cycle, two readings are recorded:
  - $R_{\text{old, final}}$: Final reading on old meter before removal.
  - $R_{\text{new, initial}}$: Starting reading on newly installed meter (typically 0.00).
- Total consumption for the billing period is:
  $$\text{Consumption} = (R_{\text{old, final}} - R_{\text{old, prev}}) + (R_{\text{new, current}} - R_{\text{new, initial}})$$

### [BR-10] Fractional Carry-Forward & Precision
- All meter calculations preserve up to 2 decimal places in kilolitres ($0.01\text{ kL} = 10\text{ litres}$).
- Residual fractional volumetric amounts are accurately carried forward to prevent rounding leakage across billing cycles.

### [BR-11] Historical Average Baseline Estimation
- Whenever estimation is required (due to anomalies), the baseline consumption is calculated as:
  - The arithmetic mean of the last 3 consecutive `NORMAL` billing periods.
  - If fewer than 3 normal periods exist, the mean of all available normal periods is used.
  - If no prior normal readings exist (e.g. brand new connection), the default category benchmark applies:
    - `DOMESTIC`: $15.00\text{ kL}$ (or $15.00 \times \text{flat\_count}$ for apartments)
    - `NON_DOMESTIC`: $35.00\text{ kL}$
    - `INDUSTRIAL`: $120.00\text{ kL}$
    - `BULK`: $0.80 \times \text{contract\_demand\_kl}$

### [BR-12] Zero Consumption Treatment
- If a connection records $0.00\text{ kL}$ consumption during a cycle, volumetric water charge is zero, but fixed minimum charges, meter rent, and applicable surcharges remain fully payable.

---

## 3. Meter Anomaly Detection & Resolution Rules

### [BR-13] Door-Locked Anomaly (`DOOR_LOCKED`)
- **Trigger**: Meter reader remarks or input indicates premises locked or meter inaccessible.
- **Action**:
  1. Record an open anomaly entry in `anomaly_register.csv`.
  2. Billed consumption is estimated using Historical Average ([BR-11]).
  3. Mark bill consumption type as `ESTIMATED`.
  4. Allow up to 3 consecutive months of `DOOR_LOCKED`. On the 3rd consecutive occurrence, issue an inspection order and an administrative warning notice.

### [BR-14] Historical Reconciliation upon Actual Reading
- **Trigger**: An actual physical reading is obtained following one or more consecutive estimated billing periods.
- **Action**:
  1. Compute Total True Consumption over the entire estimated span:
     $$\text{True Span Consumption} = R_{\text{actual}} - R_{\text{last\_actual\_before\_estimates}}$$
  2. Sum all estimated consumptions billed during the intervening periods:
     $$\text{Total Billed Estimated} = \sum \text{Estimated Consumption}$$
  3. Difference: $\Delta = \text{True Span Consumption} - \text{Total Billed Estimated}$.
  4. If $\Delta > 0$, the unbilled deficit is billed in the current cycle at average slab rates or current tier.
  5. If $\Delta < 0$, the consumer was overbilled; a financial credit adjustment is automatically applied to `audit_log.csv` and subtracted from the current bill.
  6. Close the corresponding entries in `anomaly_register.csv` with status `RECONCILED`.

### [BR-15] Stuck Meter Anomaly (`STUCK`)
- **Trigger**: Current reading equals previous reading while premises are active, or meter reader flags mechanical seizure.
- **Action**:
  1. Record in `anomaly_register.csv`.
  2. Estimate consumption using Historical Average ([BR-11]).
  3. Automatically generate a `METER_TEST_ORDER` / `REPLACE_METER` inspection record.
  4. Set anomaly status to `PENDING_INSPECTION`.

### [BR-16] Reversed Meter Anomaly (`REVERSED`)
- **Trigger**: Current reading is strictly less than previous reading without documented replacement or approved dial rollover.
- **Action**:
  1. Flag as critical anomaly `REVERSED` in `anomaly_register.csv`.
  2. Bill at Historical Average consumption.
  3. Trigger an immediate field inspection order to verify tampering or reverse installation.

### [BR-17] Broken Tamper Seal Anomaly (`TAMPER_SEAL_BROKEN`)
- **Trigger**: Field reader reports broken utility seal, bypassed meter, or magnet interference.
- **Action**:
  1. Log critical anomaly in `anomaly_register.csv` and record violation in `audit_log.csv`.
  2. Apply punitive assessed consumption:
     $$\text{Billed Consumption} = 1.50 \times \max(\text{Historical Average}, \text{Category Benchmark})$$
  3. Levy statutory tampering penalty:
     - `DOMESTIC`: ₹2,500.00
     - `NON_DOMESTIC`: ₹10,000.00
     - `INDUSTRIAL`: ₹25,000.00
     - `BULK`: ₹50,000.00
  4. Flag connection for disconnection review if penalty is not settled within 15 days.

### [BR-18] Pipe Burst Relief Concession (`BURST`)
- **Trigger**: Verified sudden burst in private plumbing where consumption spikes to $> 3.0 \times \text{Historical Average}$ and consumer provides repair certification.
- **Action**:
  1. Volumetric consumption is split:
     - Normal volume = Historical Average (billed at normal tiered rates).
     - Excess volume = $\text{Actual Consumption} - \text{Historical Average}$.
     - 50% of the excess volume is granted as disaster relief concession (waived, ₹0.00).
     - Remaining 50% of excess volume is billed at the lowest initial tier rate ($T_1$).
  2. Log adjustment details in `audit_log.csv`.

---

## 4. Tariff, Surcharges & Rebate Rules

### [BR-19] Category-Based Tiered Water Slabs
Volumetric charges are calculated progressively across consumption tiers:

#### Domestic Tariff (Per Flat Scaling)
- Tier 1 ($0 - 8\text{ kL}$): ₹7.00 per kL
- Tier 2 ($>8 - 25\text{ kL}$): ₹11.00 per kL
- Tier 3 ($>25 - 50\text{ kL}$): ₹26.00 per kL
- Tier 4 ($>50\text{ kL}$): ₹45.00 per kL
*(Note: Slab limits are multiplied by `flat_count` for apartments)*

#### Non-Domestic Tariff
- Tier 1 ($0 - 10\text{ kL}$): ₹35.00 per kL
- Tier 2 ($>10 - 25\text{ kL}$): ₹50.00 per kL
- Tier 3 ($>25 - 50\text{ kL}$): ₹75.00 per kL
- Tier 4 ($>50\text{ kL}$): ₹100.00 per kL

#### Industrial Tariff
- Tier 1 ($0 - 50\text{ kL}$): ₹60.00 per kL
- Tier 2 ($>50 - 150\text{ kL}$): ₹90.00 per kL
- Tier 3 ($>150\text{ kL}$): ₹120.00 per kL

#### Bulk Tariff
- Within contractual quota ($\le \text{contract\_demand\_kl}$): ₹45.00 per kL
- Excess beyond quota ($> \text{contract\_demand\_kl}$): ₹90.00 per kL (2.0x penal rate)

### [BR-20] Minimum Monthly Fixed Charge
- Every connection has a minimum water charge based on pipe size:
  - $15\text{mm}$: ₹100.00
  - $20\text{mm}$: ₹180.00
  - $25\text{mm}$: ₹350.00
  - $40\text{mm}$: ₹800.00
  - $50\text{mm}$: ₹1,500.00
- If the calculated volumetric water charge is less than the Minimum Charge, the Minimum Charge is levied as the water charge floor:
  $$\text{Billed Water Charge} = \max(\text{Volumetric Water Charge}, \text{Minimum Charge})$$

### [BR-21] Sewerage Disposal Charge
- Levied **only** if `sewerage_available` is `True` / `Y`.
- Calculated as 25% of Billed Water Charge, subject to a minimum charge:
  - Domestic minimum: ₹50.00
  - Non-Domestic / Industrial / Bulk minimum: ₹150.00
- If `sewerage_available` is `False`, Sewerage Charge is ₹0.00.

### [BR-22] Groundwater Borewell Discharge Surcharge
- Levied when `borewell_present` is `True` / `Y` to account for unmetered groundwater discharge into municipal sewerage drains:
  - `DOMESTIC`: ₹100.00 per month (multiplied by `flat_count` for apartments)
  - `NON_DOMESTIC`: ₹500.00 per month
  - `INDUSTRIAL`: ₹1,500.00 per month
  - `BULK`: ₹3,000.00 per month

### [BR-23] Rainwater Harvesting (RWH) Incentive & Penalty
- RWH compliance is mandatory for:
  - Pipe sizes $\ge 25\text{mm}$, OR
  - Any `INDUSTRIAL` or `BULK` connection.
- If mandatory and `rainwater_harvesting` is `False`:
  - 25% punitive surcharge levied on the Volumetric Water Charge.
- If `rainwater_harvesting` is `True` (whether mandatory or voluntary):
  - 5% green incentive rebate credited against the Volumetric Water Charge.

### [BR-24] Meter Maintenance & Service Fee
- Fixed monthly fee according to meter size:
  - $15\text{mm} - 20\text{mm}$: ₹25.00
  - $25\text{mm} - 40\text{mm}$: ₹50.00
  - $50\text{mm}$: ₹100.00

### [BR-25] Statutory Water & Sanitation Cess
- A statutory conservation cess of 4.0% is applied to:
  $$\text{Cess} = 0.04 \times (\text{Billed Water Charge} + \text{Sewerage Charge})$$

---

## 5. Billing Engine & Financial Precision

### [BR-26] Decimal Precision & Rounding Rules
- All monetary operations must be executed using Python standard library `decimal.Decimal`.
- Floating point data types are strictly prohibited in financial paths.
- Quantization is performed to 2 decimal places using `ROUND_HALF_UP`:
  $$\text{quantize}(\text{Decimal('0.01')}, \text{rounding}=\text{ROUND\_HALF\_UP})$$

### [BR-27] Bill Due Date & Prompt Payment Rebate
- The payment `due_date` is established as 15 calendar days from `bill_date`.
- If a consumer pays their full current bill on or before the `due_date`, an early-payment discount of 1.0% (capped at ₹100.00 for Domestic, ₹500.00 for Non-Domestic/Industrial/Bulk) is credited to their account for the subsequent billing cycle.

### [BR-28] Consolidated Monthly Bill Formulation
$$\begin{aligned}
\text{Current Charges} &= \text{Billed Water Charge} + \text{Sewerage Charge} + \text{Borewell Surcharge} \\
&\quad + \text{Meter Service Fee} + \text{Cess} + \text{RWH Surcharge} \\
&\quad - \text{RWH Rebate} + \text{Penalties} \\
\text{Total Payable} &= \max(0.00, \text{Current Charges} + \text{Arrears} + \text{Delayed Interest} - \text{Advance Credit})
\end{aligned}$$

---

## 6. Payment Processing & Account Ledger Rules

### [BR-29] Strict FIFO Payment Allocation Priority
Every payment transaction ingested must be allocated against outstanding consumer dues in exact priority order:
1. **Unpaid Penalties & Statutory Fines** (tampering, reconnection fees)
2. **Accrued Delayed Payment Interest**
3. **Historical Principal Arrears** (in FIFO order: oldest overdue cycle first)
4. **Current Billing Period Charges**
5. **Advance Credit Surplus**: Any remaining unallocated payment balance is stored as `advance_credit` to automatically offset future invoices.

### [BR-30] Arrears Aging Buckets
Consumer outstanding balances are partitioned into four age classes calculated from initial due date:
- `Current`: Dues from current active cycle (0 to 30 days)
- `Arrears 30`: Dues outstanding between 31 and 60 days
- `Arrears 60`: Dues outstanding between 61 and 90 days
- `Arrears 90+`: Dues outstanding over 90 days (high recovery risk)

### [BR-31] Delayed Payment Surcharge / Interest
- Overdue balances unpaid after the due date accrue simple interest at a rate of 1.5% per month (18% per annum).
- Interest is calculated at the close of each billing cycle on unpaid principal arrears:
  $$\text{Interest} = \text{Overdue Principal Arrears} \times 0.015$$
- Interest is never compounded on previously unpaid interest (no interest on interest).

### [BR-32] Advance Balance Carry-Forward
- If a consumer overpays, their account carries an `advance_credit` balance.
- In the next billing cycle, `advance_credit` is automatically deducted from `total_payable` before billing notices are finalized.

---

## 7. Supply Enforcement Rules

### [BR-33] Supply States
A connection can occupy one of three operational states:
1. `ACTIVE`: Normal water and sewerage service.
2. `RESTRICTED`: Physical flow restrictor installed (supply limited to essential drinking/sanitation trickle).
3. `DISCONNECTED`: Physical supply severed at main line; meter locked or capped.

### [BR-34] Flow Restriction Notice Trigger
- A connection is automatically transitioned to `RESTRICTED` status when:
  - Total outstanding overdue arrears $\ge$ ₹2,000.00, OR
  - Unpaid dues persist across $\ge 2$ consecutive billing cycles.
- A statutory 15-day formal restriction notice is recorded in `enforcement.csv`.

### [BR-35] Disconnection Trigger
- Physical supply is disconnected (`DISCONNECTED`) when:
  - Connection remains in `RESTRICTED` state with arrears unpaid for $\ge 30$ days, OR
  - Total outstanding arrears $\ge$ ₹5,000.00, OR
  - A confirmed `TAMPER_SEAL_BROKEN` anomaly occurs without penalty settlement.
- A disconnection order is recorded in `enforcement.csv` and supply is stopped.

### [BR-36] Reconnection Eligibility & Fee
- A disconnected connection can be restored to `ACTIVE` status only when:
  - All outstanding arrears, accrued interest, and penalties are paid in full (balance = 0.00), AND
  - The statutory `reconnection_fee` is paid:
    - `DOMESTIC`: ₹500.00
    - `NON_DOMESTIC` / `INDUSTRIAL` / `BULK`: ₹1,500.00
- Alternatively, supply can be restored via an authorized administrative command `FORCE_RECONNECT`.

---

## 8. Administrative Commands & Auditability

### [BR-37] Administrative Action Execution
The command processor must support six atomic administrative commands:
1. `INSPECT_METER`: Issues a work order for field inspection; updates anomaly status.
2. `REPLACE_METER`: Registers old meter final reading and new meter starting reading; triggers [BR-09].
3. `WAIVE_PENALTY`: Authorizes waiver of designated penalties/interest with mandatory reasoning.
4. `ADJUST_BILL`: Credits or debits an account to resolve disputes or burst concessions.
5. `FORCE_DISCONNECT`: Administrative disconnection order overriding automated criteria.
6. `FORCE_RECONNECT`: Administrative reconnection order (e.g. court stay or dispute resolution).

### [BR-38] Immutable Audit Trail
- Every transaction modifying account balances, applying waivers, altering supply status, or executing administrative commands must generate an immutable log in `audit_log.csv`.
- Each record includes: `log_id`, `timestamp`, `connection_id`, `event_type`, `authorized_by`, `description`, `debit_amount`, `credit_amount`, `balance_after`.

### [BR-39] Idempotent Billing Execution
- Re-running the billing engine for an identical period and dataset must produce bit-for-bit identical results without duplicate billing records, duplicated interest, or corrupted ledger balances.

### [BR-40] Strict Input Validation & Schema Guard
- All input files (`connections.csv`, `readings.csv`, `payments.csv`, `commands.csv`) must be parsed with strict schema validation.
- Missing required fields, unknown category enums, negative meter readings, and invalid date formats must be logged with actionable error descriptions and rejected safely without crashing the billing engine.

