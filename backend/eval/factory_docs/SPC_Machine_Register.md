# Shakti Precision Components Pvt. Ltd. — Machine Register

Plot B-14, Chakan MIDC Phase II, Pune 410501. Document SPC-MR-001, Rev 4, issued 02-Jan-2026. Owner: Maintenance (R. Kulkarni).

This register lists every powered asset on the shop floor, the controller or drive fitted, and who to call. Asset tags are painted on the machine guard and printed on every work order.

## Asset list

| Asset tag | Machine | Make / model | Controller or drive | Location | Commissioned |
|---|---|---|---|---|---|
| CNC-01 | 3-axis CNC router, 1300 x 2500 mm bed | Vihaan Machines VR-1325 | Grbl 1.1h on 32-bit controller board, limit switches on X/Y/Z | Bay 1 | Mar 2023 |
| CNC-02 | Vertical machining centre | Ace Micromatic (outsourced AMC) | Not covered by this register's SOPs | Bay 2 | Aug 2021 |
| CV-02 | Belt conveyor, wash line to packing | In-house fabricated | Siemens SINAMICS V20, 6SL3210-5BE21-5UV0 (1.5 kW, 400 V) driving 1.1 kW 4-pole motor | Bay 3 | Jun 2024 |
| PMP-01 | Coolant transfer pump | Kirloskar | Siemens SINAMICS V20, 6SL3210-5BE17-5UV0 (0.75 kW) | Coolant room | Jun 2024 |
| AC-01 | Oil-flooded screw air compressor, 11 kW | ELGi EN 11 | Built-in controller, 7.5 bar working pressure | Compressor room | Nov 2022 |
| DR-01 | Refrigerated air dryer | ELGi | — | Compressor room | Nov 2022 |

## Key drive settings (as commissioned)

CV-02 runs at 40 Hz for normal line speed. Commissioned with P1120 (ramp-up time) = 5 s and P1121 (ramp-down time) = 8 s because the loaded belt has high inertia; factory default of 10 s was too sluggish for the line. P0307 rated motor power = 1.10 kW, P0305 rated motor current = 2.6 A as per motor rating plate.

PMP-01 uses P1080 minimum frequency = 20 Hz so the pump never runs dry at low speed.

## Contacts

- Siemens drives service partner: Sahyadri Automation, Bhosari — 020-2711-XXXX (AMC no. SA/AMC/2025/118).
- ELGi compressor: ELGi authorised service centre, Pimpri — service on 2000-hour intervals.
- CNC-01 builder support: Vihaan Machines, Ahmedabad (warranty expired Mar 2025).
- Internal: Maintenance lead R. Kulkarni (ext. 214), electrician S. Pawar (ext. 219).
