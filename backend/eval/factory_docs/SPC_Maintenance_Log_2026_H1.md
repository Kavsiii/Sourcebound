# Maintenance Log — January to June 2026

Shakti Precision Components Pvt. Ltd. Breakdown and corrective maintenance register, form SPC-MF-02. Every breakdown longer than 10 minutes is entered here by the attending technician. Downtime in minutes.

| Date | Asset | Code shown | Symptom | Root cause found | Action taken | Parts used | Downtime | By |
|---|---|---|---|---|---|---|---|---|
| 2026-01-08 | CV-02 | F1 | Conveyor tripped at line start, belt fully loaded after weekend | Belt overloaded with wet parts left from Saturday | Cleared belt, restarted empty, loaded gradually | — | 25 | S. Pawar |
| 2026-01-19 | CNC-01 | ALARM:9 | Homing failed at shift start | Aluminium chips packed around Y-axis limit switch | Blew out switch area, cleaned, re-homed with $H | — | 15 | M. Jadhav |
| 2026-01-27 | AC-01 | — | Compressor tripped on high discharge temperature during afternoon | Oil cooler fins choked with dust; compressor room louvre closed | Cleaned cooler with low-pressure air, opened louvre, checked oil level | — | 70 | ELGi service + R. Kulkarni |
| 2026-02-04 | CV-02 | F1 | Tripped again on start-up, belt not overloaded this time | Someone had set P1120 ramp-up back to factory 10 s → 2 s by mistake during a panel check | Restored P1120 = 5 s as per SOP-07, locked P0003 access level to 1 | — | 40 | S. Pawar |
| 2026-02-16 | PMP-01 | A501 | Pump drive showing current limit, flow low | Coolant pump impeller jammed with swarf | Cleaned strainer and impeller | — | 55 | M. Jadhav |
| 2026-03-04 | CNC-01 | ALARM:1 | Hard limit during long 3D job, X axis | Work zero set too close to X travel end; job overran | Jogged off switch, re-homed $H, re-set work zero 30 mm inboard, re-ran from last safe line | — | 35 | R. Kulkarni |
| 2026-03-21 | CV-02 | A922 | Drive warning, motor running but belt stopped | Coupling grub screw loose, motor shaft spinning in coupling | Re-tightened grub screw with Loctite 243, added to weekly check | — | 30 | S. Pawar |
| 2026-04-09 | Skid line, PMB-200 field return | — | Customer Aquaflo reported noisy bracket bearing after 3 months | Bearing BRG-6205-2RS pressed in through inner ring at assembly; raceway brinelled | Replaced BRG-6205-2RS, retrained assembly on outer-ring pressing per QC plan; added press tool | BRG-6205-2RS x 1 | 0 (field) | QC, A. Deshmukh |
| 2026-04-28 | CNC-01 | error:22 | Job would not start from the sender | New program from CAM post-processor missing F word on first move | Returned to programming, post-processor fixed | — | 20 | M. Jadhav |
| 2026-05-12 | CV-02 | F11 | Motor overtemperature trip after 5 hours | Motor fan cover clogged with wash-line fog residue | Cleaned fan cover and fins, added to weekly cleaning | — | 60 | S. Pawar |
| 2026-05-30 | CV-02 | F3 | Several trips during evening storm | MSEB supply dips (monsoon) | Reset after supply stable; logged with electrical for stabiliser study | — | 45 | S. Pawar |
| 2026-06-11 | AC-01 | — | Air pressure at CNC-01 drop only 5.2 bar, clamps weak | Air filter element choked; 2000-hour service overdue by 300 h | ELGi service done: air filter, oil filter, oil separator check | Air filter element, oil filter | 90 | ELGi service |
| 2026-06-24 | CNC-01 | ALARM:9 | Homing failed again | Y limit switch cable connector cracked | Replaced connector, routed cable through drag chain | Connector x 1 | 50 | R. Kulkarni |

## Summary H1 2026

Total logged downtime 535 minutes. Most frequent: CV-02 drive trips (6 entries; F1 twice). Actions open: stabiliser study for F3 trips (electrical), weekly coupling and fan-cover checks added to PM plan (done).
