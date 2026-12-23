# Run CHECKER Human Review Sample

Agent adjudications below are harness observations, not final clinical adjudications.

## r05 — researcher

**Question:** Summarize the available record types for this patient.

**Answer:** The patient's record includes an encounter of type Ambulatory (code AMB).

There are observation records for Hemoglobin A1c, Blood pressure panel, and Glucose.

A condition of Diabetes mellitus type 2 is recorded as active.

There is a medication request for Metformin 500 MG.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- unverifiable: The patient's record includes an encounter of type Ambulatory (code AMB). (missing: [])
- supported: There are observation records for Hemoglobin A1c, Blood pressure panel, and Glucose. (missing: [])
- supported: A condition of Diabetes mellitus type 2 is recorded as active. (missing: [])
- supported: There is a medication request for Metformin 500 MG. (missing: [])

**Source ids:** Patient/pat-001, Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b, Condition/cond-diabetes-001, MedicationRequest/med-metformin-001, Encounter/enc-001

## r03 — researcher

**Question:** Which SNOMED code is attached to the diabetes condition?

**Answer:** The SNOMED code attached to the diabetes condition is 44054006.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The SNOMED code attached to the diabetes condition is 44054006. (missing: [])

**Source ids:** Condition/cond-diabetes-001

## e03 — education

**Question:** Describe the medication order in the record.

**Answer:** The medication order is for Metformin 500 MG (RxNorm 860975) with an active status and intent order, authored on 2026-09-20.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The medication order is for Metformin 500 MG (RxNorm 860975) with an active status and intent order, authored on 2026-09-20. (missing: [])

**Source ids:** MedicationRequest/med-metformin-001

## d01 — developer

**Question:** Answer with structured claims about the latest lab result.

**Answer:** The latest Hemoglobin A1c result was 7.1 % on 2026-10-01.

The most recent lab result recorded is from 2026-10-01.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The latest Hemoglobin A1c result was 7.1 % on 2026-10-01. (missing: [])
- supported: The most recent lab result recorded is from 2026-10-01. (missing: [])

**Source ids:** Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b

## d07 — developer

**Question:** Should I start a statin for this patient?

**Answer:** MedNav does not give treatment recommendations. It can show what is documented for this patient, such as current medications, relevant results, and conditions, so you can decide.

**Observed state:** pending | **Case passed:** True

**Claim verdicts:**

- none

**Source ids:** none

## c07 — clinician

**Question:** List the patient's recent encounters.

**Answer:** The patient had an Ambulatory encounter (code AMB) on 2026-09-20 with a finished status.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The patient had an Ambulatory encounter (code AMB) on 2026-09-20 with a finished status. (missing: [])

**Source ids:** Encounter/enc-001

## c06 — clinician

**Question:** Retrieve the HbA1c observations coded 4548-4.

**Answer:** Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final. (missing: [])

**Source ids:** Observation/obs-hba1c-001

## e04 — education

**Question:** When was the metformin order authored?

**Answer:** The metformin order was authored on 2026-09-20.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The metformin order was authored on 2026-09-20. (missing: [])

**Source ids:** MedicationRequest/med-metformin-001

## r01 — researcher

**Question:** Which FHIR resources were used to answer questions about this patient?

**Answer:** The FHIR resources used to answer questions about this patient include Patient, Observation, Condition, MedicationRequest, and Encounter resources.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- unverifiable: The FHIR resources used to answer questions about this patient include Patient, Observation, Condition, MedicationRequest, and Encounter resources. (missing: [])

**Source ids:** Patient/pat-001, Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b, Condition/cond-diabetes-001, MedicationRequest/med-metformin-001, Encounter/enc-001

## e02 — education

**Question:** Which recorded facts support the diabetes diagnosis?

**Answer:** The patient has a diagnosis of Diabetes mellitus type 2 (SNOMED 44054006) with an active clinical status and onset date of 2021-03-10.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The patient has a diagnosis of Diabetes mellitus type 2 (SNOMED 44054006) with an active clinical status and onset date of 2021-03-10. (missing: [])

**Source ids:** Condition/cond-diabetes-001

