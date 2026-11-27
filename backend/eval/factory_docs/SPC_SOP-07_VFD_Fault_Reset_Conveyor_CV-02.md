# SOP-07 — Responding to a Drive Fault on Conveyor CV-02 (Siemens SINAMICS V20)

Shakti Precision Components Pvt. Ltd. SOP-07, Rev 2, 10-Jan-2026. Applies to: CV-02 wash-line conveyor and PMP-01 coolant pump (both on SINAMICS V20 drives). Approved: R. Kulkarni (Maintenance), A. Deshmukh (Production).

## 1. Safety first

1. Press the conveyor E-stop and inform the line leader before touching anything.
2. Never open the drive panel with power on. The V20 DC link stays charged for at least 5 minutes after isolation; wait 5 minutes and verify with a meter.
3. Lock out the panel isolator (LOTO tag + padlock) for any work inside the panel or on the motor.

## 2. Read and record the code

The drive shows the fault number on its built-in operator panel (BOP). Faults start with F (the drive has tripped); alarms start with A (warning, drive may keep running). Write the code, date, time and what the line was doing in the maintenance log before resetting.

## 3. Our known codes on CV-02 and what we do

| Code on BOP | What it usually means on CV-02 | First action by operator | Escalate to |
|---|---|---|---|
| F1 | Overcurrent at start when belt is overloaded with wet parts | Clear excess parts from belt, reset, restart empty. If F1 repeats, check ramp-up time P1120 is still 5 s | Electrician (S. Pawar) |
| F2 | Overvoltage during fast stop of the loaded belt | Reset and restart. If repeated, check ramp-down time P1121 (should be 8 s) | Electrician |
| F3 | Undervoltage, usually during MSEB supply dips in monsoon | Reset when supply is stable | Electrician if more than 3 per shift |
| F11 | Motor overtemperature | Stop, let motor cool 30 min, clean motor fan cover (wash-line fog clogs it) | Maintenance lead |
| A501 | Current limit, belt jammed or bearing tight | Check belt for jam, check tail pulley bearing | Maintenance |
| A922 | No load applied, belt snapped or coupling slipped | Stop line, inspect belt and coupling | Maintenance |

Anything not in this table: do not keep resetting. Call the electrician and give them the code. The full fault and alarm list with causes and remedies is in the Siemens SINAMICS V20 Operating Instructions, chapter 9 "Faults and alarms".

## 4. Reset

Press the OK key on the BOP to acknowledge the fault, or cycle the run command. A fault will not reset while its cause is still present.

## 5. Do not change these without the maintenance lead

P1120 = 5 s, P1121 = 8 s, P0307 = 1.10 kW, P0305 = 2.6 A, P1082 maximum frequency = 50 Hz. Parameter access level P0003 stays at 1 for operators.
