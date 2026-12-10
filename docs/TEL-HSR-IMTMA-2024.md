---
id: TEL-HSR-IMTMA-2024
title: Smart Factory with Implemented Innovations (IMTMA-ACE 2024)
rev: 2024
date: 2026-12-09
---
# Smart Factory with Implemented Innovations (IMTMA-ACE 2024)

Source file: Tata-electronics-Non-Auto-Sector.pdf. AI transcription of text, charts and flowcharts.
Pages left out (personal data): 7.


## Page 1
### TATA Electronics Hosur Plant

### Smart Factory with Implemented innovations

### 1.Brief description of the project

Tata Electronics pioneers in the EMS Industry with the vision to develop a strong supply chain base for Electronics Manufacturing Services in our nation, creating more job opportunities to benefit the nation's economic growth.

### Roadmap / Milestones
* **2020:** TATA Electronics (Greenfield)
* **2021:** TATA Electronics (First Product shipped)
* **2022-2023:** TATA Electronics (Customer Flagship model NPI and Phase 1: Mass Production 60k/day volume)
* **2024-2025:** TATA Electronics (Phase 2 Mass Production 1 Lakh/day volume)

In the EMS industry, new product development and mass production sustenance need to be carried out in a very short span to cater to customer demand. Tata Electronics had to face challenges and risks involved in the conventional method of production ramp-up. The demand for digital gadgets is exponential. To meet the global supply chain demand, Tata Electronics planned a massive factory setup with a capacity of 1 lakh mobile enclosures per day in two phases, i.e., three enclosures can be made every second. Factory readiness is expected to be completed in a very short span of six months.

### 2.Trigger for the project

* **CNC Landscape:** 72% CNC Process Landscape in Mobile Enclosure Manufacturing

### Problem Statement

#### PM Level (Skill dependent)
* The machine bring up time for 4000+ CNC machine is high and faced difficulties to meet program schedule. (Delay of 2 months estimated)
* High skill level (L4) CNC Machine setters were required for the machine bring up activities.

#### Operations Level (Process Variabilities)
* Sustaining the SPC Dims was challenging with 200+ Precision micro cutters.
* In Phase 1: 60k/day factory , 6000+ cutters change every day in the CNC machines.

#### Business Level (High Lead time)
* The Local manufacturers faced challenges to deliver the fixture on time, as the CNC fixture design is complex with more critical to quality (CTQ).
* The fixture delivery lead time was major bottle-neck in the Program schedule

---
IMTMA-ACE MICROMATIC- PRODUCTIVITY CHAMPIONSHIP AWARDS 2024 | Page 1 of 7

## Page 2
### TATA Electronics Hosur Plant

### 3.Solution generation, Innovation and Complexity

### Innovation Project 1: Auto-Skim machining for CNC Fixtures

#### Problem statement:
* Fixture CTQ dims are having very stringent tolerances, leads to challenges for fixture manufacturers
* Conventional method of skim cut machining and inspection takes about 240mins/Machine (Impacting 4000+ CNC machine bring up)

#### Flow Diagram for Auto Skim Algorithm:
1. START
2. Probing & update work offset value in G54.1 P40
3. Inspection Program verification (Fixture alignment)
4. Check: Actual vs Master?
   * If No -> Perform skim cut operation on Fixture (Rest pad) -> Proceed to step 5
   * If Yes -> Proceed to step 5
5. Check diameter and XY position of Dowel pins and update the value in G54.1 P42
6. Check: Actual vs Master?
   * If Yes -> END
   * If No -> Perform skim cut on Fixture (Dowel pin) -> END

#### Conventional Method:
* **Step 1:** L plate loading and manual alignment using dial gauge
* **Step 2:** Inspect the L plate before skim cut to find rest pad stock
* **Step 3:** Manual Skim cut operation
* **Step 4:** Re inspect L plate after skim cut to check required dimension

#### Innovative Method (01: Auto- Skim Program Run):
* Load L Plate / Fixture : Respective accessories and Run Auto Cycle
* Manual Alignment/ Inspection: Eliminated (30 min/machine)
* Machine Door Open condition: Eliminated (180 min/machine)
* Repeat activity (Inspection/ alignment): Eliminated (30 min/machine)
* **Result:** Machine Bring up time reduced from 240 to 50 min/machine

---

### Innovation Project 2: Smart-cutter compensation for CNC Cutters

#### Problem statement:
* Every Cutter change/breakage, cutter wear compensation to be entered manually
* Setter must give manual correction in Cutter's Height wear offset (L4 Level skill required)

#### Flow Diagram for Smart Cutter Compensation:
1. Cutter Change
2. Manual Height offset Entry
3. Part Loading & Cycle Start
4. Macro Verify with New & Old Height Offset:
   * If NO -> Start Machining & Cycle End
   * If YES -> Proceed to step 5
5. Δ T01 Offset ≠ 0
6. Automatically Machine reference cut with T01 Cutter
7. Auto- check reference cut with Probe
8. Probe Find Delta between CAM v/s Actual Value
9. Auto validate to Tolerance range ±0.030:
   * If NO -> Alarm
   * If YES -> Automatically Update AUTO correction in T01 Tool Wear Offset
10. Continue Part Cutting Process
11. Same Cycle Repeats for All New Changed Tools

#### Conventional Method:
* **Step 1:** New cutter change (After Life Over/Breakage)
* **Step 2:** Enter new tool height offset & machine the part
* **Step 3:** Part inspection to check for correction
* **Step 4:** Manual H wear offset entry basis inspection report and Re-offer part

#### Innovative Method (01: Smart wear offset compensate):
* New Cutter change and enter new height offset and start cycle
* Inspection time post cutter change: Eliminated (50min/machine)
* Manual H wear offset entry post Inspection Report validation: Eliminated
* Second part to validate correction NG Part Eliminated (10min/machine)
* **Result:** Machine downtime reduced from 60 to 2 min/machine. Availability increased by 5%

---
IMTMA-ACE MICROMATIC- PRODUCTIVITY CHAMPIONSHIP AWARDS 2024 | Page 2 of 7

## Page 3
### TATA Electronics Hosur Plant

### Innovation Project 3: Auto-DDR Centre for Work offset

#### Problem statement:
* CNC Machine High setup time (75 min/Machine)
* 4000+ CNC Machines to be setup within 15 days to meet customer demand.

#### Flow Diagram for Auto DDR:
1. START
2. Kinematic Cycle - DLS Program Run
3. Auto update DDR-YZ center in work offset column
4. Check: Y= 199.9±1, Z= 328.5±1?
   * If No -> Alarm
   * If Yes -> End

*Diagram elements: DDR Table, P1, P2, P3, Sphere, Pivot point, Probe, OPERATOR SIDE*

#### Conventional Method:
* **Step 1:** Mandrel mounting and alignment (Runout / Straightness)
* **Step 2:** Master Tool check to find single point on mandrel OD.
* **Step 3:** Manual calculation
* **Step 4:** Manual entry in HMI to respective work offset

#### Innovative Method (01: Auto- DDR centre):
* Mount the Sphere and start DLS program (10min/machine)
* Mandrel mounting and alignment: Eliminated (60 min/machine)
* Master tool check on mandrel: Eliminated (5 min/machine)
* Manual calculation and entry in HMI: Eliminated (10 min/machine)
* **Result:** Machine Bring up time reduced from 75 to 10 min/machine

---

### 4.Implementation

#### Innovation Brainstorming

* **01 | 1 Learn:**
  * Understanding the CNC Fixture Design complexity and CTQ parameters
  * Learning Cutter Life study and Process stabilities during cutter change
  * DDR Centre- Manual method decoded

* **02 | 2 Ideation:**
  * Auto skim machining on CNC fixtures
  * Smart Cutter Compensation (SCC)
  * Auto DDR Centre (Kinematic cycle)

* **03 | 3 Analyse:**
  * Algorithm for 3 innovative ideas tested in NPI machines
  * Results measured and validated

* **04 | 4 Scale:**
  * Scaling up all the Ideas in Production Line
  * Estimated Benefits are captured

* **05 | 5 Implement:**
  * Ideas evaluated, approved by CFT and customer
  * Rolled into Mass Production (MP) factory with capacity of 60K/day volume

---
IMTMA-ACE MICROMATIC- PRODUCTIVITY CHAMPIONSHIP AWARDS 2024 | Page 3 of 7

## Page 4
### TATA Electronics Hosur Plant

### 5.Results and Impacts

#### Tangible Benefits
| Metric Category | Metric | Baseline / Before | Achieved / After | Impact / Result |
|---|---|---|---|---|
| Productivity (P) | Machine Availability (A*P) | 88% | 93.0% | Improved by 5% |
| Quality (Q) | Product FPY (First Pass Yield) | 90% | 99.5% | Improved from 90% to 99.5% |
| Cost (C) | Revenue Generation | - | - | 380 mINR/Year (Recurring) |
| Delivery (D) | Factory Project Lead time | 8 Months | 6 Months | Reduced from 8 to 6 months |

#### Intangible Benefits
| Metric Category | Benefit |
|---|---|
| Morale (M) | Learned to develop the Innovative algorithm |
| Environment (E) | Carbon footprint reduction 240 tonnes'/year |

* **Cost Savings to the Company:** 380 mINR / Year (~Recurring) Ratified by Fin Controller.
* **Societal Impact:** Reduction of 240 tonnes' of Carbon Footprint equates 9600 Trees/Year

---

### 6.Business sustainability and Future Focus

* Our innovation mapped to **Sustainable Development Goal 9 (Goal 9 or SDG 9)** is about "**Industry, innovation and infrastructure**" and is one of the 17 Sustainable Development Goals adopted by the **United Nations General Assembly** in 2015.
* SDG 9 aims to build resilient infrastructure, promote sustainable industrialization and foster innovation.

*Banner: INDUSTRY, INNOVATION AND INFRASTRUCTURE*
*Callout: Innovation resulting, TATA Joins the Sustainable goal set by UNO*

---
IMTMA-ACE MICROMATIC- PRODUCTIVITY CHAMPIONSHIP AWARDS 2024 | Page 4 of 7

## Page 5
### TATA Electronics Hosur Plant

* Implemented Innovations Deskilled the skilled works to "**Create the Gendre equality**", so women also can do highly skilled CNC setting work, which is men dominated industrial works.

> "How important it is for us to recognize and celebrate our heroes and she-roes!"
> 
> — [person]

### 7. Resource Impact

#### No.of Patents Applied
| Period | Value |
|---|---|
| FY22-23 | 0 |
| FY23-24 | 1 |

#### OEE
| Status | Value |
|---|---|
| Before | 87% |
| After | 92% |

#### Scrap Elimination
| Status | Value |
|---|---|
| Before | 8.1% |
| After | 0.5% |

#### Kaizen Submission
| Period | Value |
|---|---|
| FY21-22 | 410 |
| FY22-23 | 530 |
| FY23-24 | 750 |

#### Utility Cost/month (mINR)
| Status | Value |
|---|---|
| Before | 45 |
| After | 19 |

#### CNC Setters Utilization (machines/setter)
| Status | Value |
|---|---|
| Before | 12 |
| After | 20 |

---
IMTMA-ACE MICROMATIC- PRODUCTIVITY CHAMPIONSHIP AWARDS 2024 | Page 5 of 7

## Page 6
### TATA Electronics Hosur Plant

### 8. Business Metrics

*Callout: Fastrack 2 Million Production*

#### Factory Mass Production Ramp
| Month | % Prod Achievement (of target) |
|---|---|
| Jan'24 | 2% |
| Feb'24 | 11% |
| Mar'24 | 31% |
| April'24 | 51% |
| May'24 | 71% |
| June'24 | 98% |

The chart also shows a cumulative production line (axis up to 3,000,000) passing the 2 million production mark; individual monthly values are not readable.

*Annotations on chart:*
* Jan'24 - Feb'24: Implemented Innovations, pathway for Faster Factory SOP
* Mar'24: Est. SOP
* June'24: Implemented Innovations , boosted June'24 Prod

---

### 9.Horizontal Deployment scope

* All innovative ideas will be horizontally implemented in **Phase 2 Factory** set-up.
* All ideas shared across **TATA group** to implement with immediate effect.

#### Deployment Locations (India Map):
* Pantnagar
* Sanand
* Pune
* Hosur
* Jamshedpur

---
IMTMA-ACE MICROMATIC- PRODUCTIVITY CHAMPIONSHIP AWARDS 2024 | Page 6 of 7
