# SOP-03 — CNC-01 Router Start-up, Homing and Alarm Recovery

Shakti Precision Components Pvt. Ltd. SOP-03, Rev 3, 05-Dec-2025. Machine: CNC-01 Vihaan VR-1325 router, Grbl 1.1h controller, sender software on the shop PC. Approved: R. Kulkarni.

## 1. Daily start-up

1. Check the air supply from AC-01 is at least 6 bar at the router drop (dust shoe and clamps need it).
2. Switch on the control cabinet, then the spindle VFD, then the PC sender software. Connect to the controller.
3. On connect the controller is in ALARM state on purpose (homing is enabled, setting $22=1). Do not unlock with $X. Run the homing cycle with $H.
4. After homing completes, load the job, set work zero on the part, and run the job's first pass with the feed override at 50%.

## 2. Alarm recovery

Grbl reports alarms as ALARM:x and command errors as error:x. Our common ones:

| Message | What happened on CNC-01 | What to do |
|---|---|---|
| ALARM:9 | Homing failed: a limit switch was not found during $H | Clean chips from the X/Y limit switches, check the switch cable plug, then $H again |
| ALARM:1 | Hard limit hit during a job; machine position is lost | Jog off the switch carefully, then re-home with $H before continuing. Never just $X and continue the job |
| ALARM:2 | Soft limit: the program would move outside the bed travel | Check work zero and the program extents; do not unlock and force it |
| error:9 | G-code locked out because the machine is in alarm state | Clear the alarm first (usually re-home) |
| error:22 | Feed rate not set in the program | Program is missing an F word; send back to programming |

## 3. Safe unlock

$X (kill alarm lock) is only allowed by the maintenance lead or shift supervisor, and only to jog the machine off a switch. After any $X the machine must be re-homed before cutting.

## 4. Shutdown

Park the gantry at the rear, stop the spindle VFD, close the sender, switch off the cabinet, drain the air filter bowl.
