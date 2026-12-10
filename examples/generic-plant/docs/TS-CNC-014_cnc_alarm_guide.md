---
id: TS-CNC-014
title: CNC Machining Centre Alarm Guide (CNC-01 to CNC-04)
rev: B
date: 2026-05-12
---
# CNC Machining Centre Alarm Guide

> SAMPLE DOCUMENT — replace with your plant's controlled documents.

## 1. General Rules
- Always read the full alarm text on the HMI and note the alarm code, machine ID and time.
- Press RESET once only. If the alarm returns, do not keep resetting — follow the table below.
- Operators may perform checks marked **[OP]**. Checks marked **[MT]** are for maintenance technicians only.

## 2. AL-101 Spindle Overload
Likely causes: worn or chipped tool; feed rate too high for the material; chip packing in the flute.
1. [OP] Stop the cycle, open the door after the spindle stops, inspect the tool for chipping or wear.
2. [OP] Clear chips from the tool and fixture with the chip hook (never by hand).
3. [OP] Replace the tool if worn; record in the tool life sheet.
4. [MT] Check spindle load history on the diagnostics page; if load exceeds **120 %** on a new tool, inspect spindle bearings.
Escalate: if AL-101 repeats twice in one shift, raise a maintenance ticket.

## 3. AL-204 Coolant Low Level
Likely causes: low coolant in tank; float switch stuck; coolant pump strainer blocked.
1. [OP] Check the coolant tank sight glass. Minimum level is the **red MIN line**.
2. [OP] Top up with pre-mixed coolant from the central system (concentration **6–8 %**, check with refractometer).
3. [OP] Press RESET.
4. [MT] If the level is OK but the alarm persists, apply LOTO and check float switch LS-21 for sludge.
5. [MT] Clean pump strainer ST-2 (part no. **CNC-ST2-080**).
Escalate: if the alarm persists after step 3, call maintenance.

## 4. AL-317 Tool Changer Position Error
Likely causes: tool pocket not seated; ATC arm proximity sensor PX-5 dirty or misaligned; low air pressure.
1. [OP] Check the air pressure gauge at the machine FRL: must be **5.5–6.5 bar**.
2. [OP] Do NOT enter the tool changer area. Call maintenance.
3. [MT] Apply LOTO (electrical + pneumatic). Clean PX-5 and check sensing gap **1.0 ± 0.2 mm**.
4. [MT] Run ATC recovery from the maintenance menu only after LOTO is removed and guards are closed.

## 5. AL-450 Axis Following Error (X/Y/Z)
Likely causes: collision or obstruction; way lube low; servo drive fault.
1. [OP] Check for a crash or obstruction in the work area. If there was a collision, stop and call maintenance.
2. [OP] Check the way lube reservoir level.
3. [MT] Check servo drive fault history and axis backlash. Do not reset more than once after a collision.
