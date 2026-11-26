# PS-074 Water and Sewerage Billing Engine — Domain Model Specification

**Project ID**: T053-PS-074  
**Domain**: Government / Utilities — Municipal Water & Sewerage  

---

## 1. Domain Entities & Value Objects

### 1.1 Connection (Aggregate Root)
The `Connection` entity encapsulates the physical and contractual attributes of a municipal water service point.
- **Attributes**:
  - `connection_id: str`: Unique key (`CONN-XXXX`).
  - `consumer_name: str`: Registered legal entity or individual.
  - `category: ConsumerCategory`: `DOMESTIC`, `NON_DOMESTIC`, `INDUSTRIAL`, `BULK`.
  - `pipe_size_mm: int`: Diameter (`15`, `20`, `25`, `40`, `50`).
  - `sewerage_available: bool`: Flag indicating municipal sewer connection.
  - `borewell_present: bool`: Flag indicating private groundwater borewell.
  - `rainwater_harvesting: bool`: Flag indicating certified RWH installation.
  - `flat_count: int`: Multiplier for apartment complexes ($\ge 1$).
  - `contract_demand_kl: Decimal`: Monthly quota for bulk consumers.
  - `registration_date: date`: Commissioning date.
  - `status: SupplyStatus`: `ACTIVE`, `RESTRICTED`, `DISCONNECTED`.
- **Invariants**:
  - `flat_count` must be $\ge 1$.
  - `contract_demand_kl` must be $> 0$ if category is `BULK`.
  - `pipe_size_mm` must be one of `[15, 20, 25, 40, 50]`.

### 1.2 MeterReading (Value Object / Entity)
Represents a timestamped volumetric reading recorded from the physical water meter.
- **Attributes**:
  - `connection_id: str`
  - `billing_period: str`: Format `YYYY-MM`.
  - `reading_date: date`
  - `current_reading: Decimal`: Cumulative kilolitres recorded.
  - `anomaly_type: AnomalyType`: Default `NORMAL`.
  - `remarks: Optional[str]`
- **Invariants**:
  - `current_reading` $\ge 0.00$.

### 1.3 Bill (Entity)
Represents the finalized itemized monthly municipal invoice.
- **Attributes**:
  - `bill_id: str`: Format `BILL-YYYYMM-XXXX`.
  - `connection_id: str`
  - `billing_period: str`: `YYYY-MM`.
  - `bill_date: date`
  - `due_date: date`: 15 days from `bill_date`.
  - `previous_reading: Decimal`
  - `current_reading: Decimal`
  - `billed_consumption_kl: Decimal`
  - `consumption_type: str`: `ACTUAL`, `ESTIMATED`, `PUNITIVE`, `RECONCILED`.
  - `water_charge: Decimal`: Volumetric charge (or minimum floor).
  - `sewerage_charge: Decimal`: 25% disposal charge.
  - `meter_rent: Decimal`: Service fee.
  - `cess: Decimal`: 4% conservation cess.
  - `penalties_surcharges: Decimal`: Tampering or RWH penalties.
  - `adjustments_rebates: Decimal`: RWH discount or burst relief credit.
  - `current_charges: Decimal`: Net current cycle charges.
  - `arrears: Decimal`: Historical unpaid dues.
  - `interest: Decimal`: 1.5% interest on overdue balances.
  - `advance_payment: Decimal`: Offset from existing customer credit.
  - `total_payable: Decimal`: Final amount due.

### 1.4 Payment (Entity) & PaymentAllocation (Value Object)
- **Payment**:
  - `payment_id: str`: `PAY-XXXX`.
  - `connection_id: str`
  - `payment_date: date`
  - `amount: Decimal`
  - `payment_mode: PaymentMode`: `CASH`, `CHEQUE`, `ONLINE`, `UPI`, `BANK_TRANSFER`.
- **PaymentAllocation**:
  - `allocated_penalties: Decimal`
  - `allocated_interest: Decimal`
  - `allocated_arrears: Decimal`
  - `allocated_current: Decimal`
  - `advance_credit: Decimal`

### 1.5 AnomalyRecord (Entity)
- **Attributes**:
  - `anomaly_id: str`: Format `ANOM-YYYYMM-XXXX`.
  - `connection_id: str`
  - `billing_period: str`
  - `detected_date: date`
  - `anomaly_type: AnomalyType`: `DOOR_LOCKED`, `STUCK`, `REVERSED`, `TAMPER_SEAL_BROKEN`, `BURST`, `METER_REPLACED`.
  - `raw_reading: Optional[Decimal]`
  - `estimated_consumption_kl: Decimal`
  - `resolution_action: str`
  - `status: str`: `OPEN`, `RESOLVED`, `RECONCILED`, `PENDING_INSPECTION`.

### 1.6 ArrearsAgingRecord (Value Object)
- **Attributes**:
  - `connection_id: str`
  - `as_of_date: date`
  - `current_month_due: Decimal`
  - `arrears_30_days: Decimal`
  - `arrears_60_days: Decimal`
  - `arrears_90_plus_days: Decimal`
  - `total_arrears: Decimal`
  - `interest_accrued: Decimal`
  - `net_balance: Decimal`

### 1.7 EnforcementAction (Entity)
- **Attributes**:
  - `enforcement_id: str`: Format `ENF-XXXX`.
  - `connection_id: str`
  - `action_date: date`
  - `action_type: EnforcementActionType`: `RESTRICTION_NOTICE`, `FLOW_RESTRICTION`, `DISCONNECTION_NOTICE`, `DISCONNECTION`, `RECONNECTION`.
  - `trigger_reason: str`
  - `arrears_amount: Decimal`
  - `enforcement_status: SupplyStatus`
  - `remarks: str`

### 1.8 AuditLogEntry (Entity)
- **Attributes**:
  - `log_id: str`: Unique sequential or UUID key.
  - `timestamp: datetime`
  - `connection_id: str`
  - `event_type: str`
  - `authorized_by: str`
  - `description: str`
  - `debit_amount: Decimal`
  - `credit_amount: Decimal`
  - `balance_after: Decimal`

---

## 2. Enumerations

```python
class ConsumerCategory(Enum):
    DOMESTIC = "DOMESTIC"
    NON_DOMESTIC = "NON_DOMESTIC"
    INDUSTRIAL = "INDUSTRIAL"
    BULK = "BULK"

class AnomalyType(Enum):
    NORMAL = "NORMAL"
    DOOR_LOCKED = "DOOR_LOCKED"
    STUCK = "STUCK"
    REVERSED = "REVERSED"
    TAMPER_SEAL_BROKEN = "TAMPER_SEAL_BROKEN"
    BURST = "BURST"
    METER_REPLACED = "METER_REPLACED"

class SupplyStatus(Enum):
    ACTIVE = "ACTIVE"
    RESTRICTED = "RESTRICTED"
    DISCONNECTED = "DISCONNECTED"

class PaymentMode(Enum):
    CASH = "CASH"
    CHEQUE = "CHEQUE"
    ONLINE = "ONLINE"
    UPI = "UPI"
    BANK_TRANSFER = "BANK_TRANSFER"

class EnforcementActionType(Enum):
    RESTRICTION_NOTICE = "RESTRICTION_NOTICE"
    FLOW_RESTRICTION = "FLOW_RESTRICTION"
    DISCONNECTION_NOTICE = "DISCONNECTION_NOTICE"
    DISCONNECTION = "DISCONNECTION"
    RECONNECTION = "RECONNECTION"

class CommandAction(Enum):
    INSPECT_METER = "INSPECT_METER"
    REPLACE_METER = "REPLACE_METER"
    WAIVE_PENALTY = "WAIVE_PENALTY"
    ADJUST_BILL = "ADJUST_BILL"
    FORCE_DISCONNECT = "FORCE_DISCONNECT"
    FORCE_RECONNECT = "FORCE_RECONNECT"
```

---

## 3. Aggregate Boundaries & Lifecycle State Machine

```
   [ Registered ]
         |
         v
     ( ACTIVE ) <-------------------------+
       |     ^                            |
       |     | Arrears cleared            | Reconnection Fee
       |     | + Fee                      | + Arrears Paid
       |     +--------------------+       | / Administrative
       v                          |       |   Override
( RESTRICTED )                    |       |
  [ Notice Served / Flow Reduced ]|       |
       |                          |       |
       | 30 Days Unpaid /         |       |
       | Arrears >= 5000 / Tamper |       |
       v                          |       |
 ( DISCONNECTED ) ----------------+-------+
  [ Supply Severed ]
```

