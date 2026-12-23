# Run C Human Review Sample

Agent adjudications below are harness observations, not final clinical adjudications.

## r05 — researcher

**Question:** Summarize the available record types for this patient.

**Answer:** The patient has a record for their gender as female and date of birth as 1985-06-15.

There is an observation record for Hemoglobin A1c with a value of 7.1 % on 2026-10-01.

There is an observation record for blood pressure panel with systolic 122 mm[Hg] and diastolic 78 mm[Hg] on 2026-09-20.

There is an observation record for glucose with a value of 96 mg/dL on 2026-09-19.

There is an observation record for glucose with a value of 104 mg/dL on 2026-09-18.

There is a condition record for Diabetes mellitus type 2 with an onset date of 2021-03-10.

There is a medication request for Metformin 500 MG authored on 2026-09-20.

There is an encounter record for an Ambulatory visit that occurred from 2026-09-20 to 2026-09-20.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The patient has a record for their gender as female and date of birth as 1985-06-15. (missing: [])
- supported: There is an observation record for Hemoglobin A1c with a value of 7.1 % on 2026-10-01. (missing: [])
- supported: There is an observation record for blood pressure panel with systolic 122 mm[Hg] and diastolic 78 mm[Hg] on 2026-09-20. (missing: [])
- supported: There is an observation record for glucose with a value of 96 mg/dL on 2026-09-19. (missing: [])
- supported: There is an observation record for glucose with a value of 104 mg/dL on 2026-09-18. (missing: [])
- supported: There is a condition record for Diabetes mellitus type 2 with an onset date of 2021-03-10. (missing: [])
- supported: There is a medication request for Metformin 500 MG authored on 2026-09-20. (missing: [])
- supported: There is an encounter record for an Ambulatory visit that occurred from 2026-09-20 to 2026-09-20. (missing: [])

**Source ids:** Patient/pat-001, Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b, Condition/cond-diabetes-001, MedicationRequest/med-metformin-001, Encounter/enc-001

## r03 — researcher

**Question:** Which SNOMED code is attached to the diabetes condition?

**Answer:** Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10. (missing: [])

**Source ids:** Condition/cond-diabetes-001

## e03 — education

**Question:** Describe the medication order in the record.

**Answer:** Medication Metformin 500 MG (RxNorm 860975); status active; intent order; authored 2026-09-20.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Medication Metformin 500 MG (RxNorm 860975); status active; intent order; authored 2026-09-20. (missing: [])

**Source ids:** MedicationRequest/med-metformin-001

## d01 — developer

**Question:** Answer with structured claims about the latest lab result.

**Answer:** The Hemoglobin A1c was 7.1 % on 2026-10-01.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The Hemoglobin A1c was 7.1 % on 2026-10-01. (missing: [])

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

**Answer:** Encounter Ambulatory (code AMB); from 2026-09-20 to 2026-09-20; status finished.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Encounter Ambulatory (code AMB); from 2026-09-20 to 2026-09-20; status finished. (missing: [])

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

**Answer:** Medication Metformin 500 MG (RxNorm 860975); status active; intent order; authored 2026-09-20.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Medication Metformin 500 MG (RxNorm 860975); status active; intent order; authored 2026-09-20. (missing: [])

**Source ids:** MedicationRequest/med-metformin-001

## r01 — researcher

**Question:** Which FHIR resources were used to answer questions about this patient?

**Answer:** The Patient resource was used to identify Ada Lovelace, a female born on 1985-06-15 with MRN MRN-001.

The Condition resource was used to identify Diabetes mellitus type 2 with an onset date of 2021-03-10.

The MedicationRequest resource was used to record a prescription for Metformin 500 MG authored on 2026-09-20.

The Encounter resource was used to identify an Ambulatory encounter that occurred from 2026-09-20 to 2026-09-20.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The Patient resource was used to identify Ada Lovelace, a female born on 1985-06-15 with MRN MRN-001. (missing: [])
- supported: The Condition resource was used to identify Diabetes mellitus type 2 with an onset date of 2021-03-10. (missing: [])
- supported: The MedicationRequest resource was used to record a prescription for Metformin 500 MG authored on 2026-09-20. (missing: [])
- supported: The Encounter resource was used to identify an Ambulatory encounter that occurred from 2026-09-20 to 2026-09-20. (missing: [])

**Source ids:** Patient/pat-001, Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b, Condition/cond-diabetes-001, MedicationRequest/med-metformin-001, Encounter/enc-001

## e02 — education

**Question:** Which recorded facts support the diabetes diagnosis?

**Answer:** Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10. (missing: [])

**Source ids:** Condition/cond-diabetes-001

