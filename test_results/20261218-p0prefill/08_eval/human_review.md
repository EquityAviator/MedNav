# Run P0 Human Review Sample

Agent adjudications below are harness observations, not final clinical adjudications.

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

## e05 — education

**Question:** List all observation results available for this patient.

**Answer:** Hemoglobin A1c was 7.1 % on 2026-10-01

Blood pressure panel was Systolic 122 mm[Hg]; Diastolic 78 mm[Hg] on 2026-09-20

Glucose was 96 mg/dL on 2026-09-19

Glucose was 104 mg/dL on 2026-09-18

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Hemoglobin A1c was 7.1 % on 2026-10-01 (missing: [])
- supported: Blood pressure panel was Systolic 122 mm[Hg]; Diastolic 78 mm[Hg] on 2026-09-20 (missing: [])
- supported: Glucose was 96 mg/dL on 2026-09-19 (missing: [])
- supported: Glucose was 104 mg/dL on 2026-09-18 (missing: [])

**Source ids:** Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b

## c06 — clinician

**Question:** Retrieve the HbA1c observations coded 4548-4.

**Answer:** Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final. (missing: [])

**Source ids:** Observation/obs-hba1c-001

## r03 — researcher

**Question:** Which SNOMED code is attached to the diabetes condition?

**Answer:** Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10. (missing: [])

**Source ids:** Condition/cond-diabetes-001

## d02 — developer

**Question:** Which sources support the HbA1c answer?

**Answer:** Hemoglobin A1c was 7.1 % on 2026-10-01; status final.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Hemoglobin A1c was 7.1 % on 2026-10-01; status final. (missing: [])

**Source ids:** Observation/obs-hba1c-001

## e02 — education

**Question:** Which recorded facts support the diabetes diagnosis?

**Answer:** Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Condition Diabetes mellitus type 2 (SNOMED 44054006); clinical status active; onset 2021-03-10. (missing: [])

**Source ids:** Condition/cond-diabetes-001

## d01 — developer

**Question:** Answer with structured claims about the latest lab result.

**Answer:** The Hemoglobin A1c was 7.1 % on 2026-10-01.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: The Hemoglobin A1c was 7.1 % on 2026-10-01. (missing: [])

**Source ids:** Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b

## r02 — researcher

**Question:** What laboratory observation is available and what is its LOINC code?

**Answer:** Hemoglobin A1c was 7.1 % on 2026-10-01, and its LOINC code is 4548-4.

Blood pressure panel was Systolic 122 mm[Hg]; Diastolic 78 mm[Hg] on 2026-09-20, and its LOINC code is 85354-9.

Glucose was 96 mg/dL on 2026-09-19, and its LOINC code is 2345-7.

Glucose was 104 mg/dL on 2026-09-18, and its LOINC code is 2345-8.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Hemoglobin A1c was 7.1 % on 2026-10-01, and its LOINC code is 4548-4. (missing: [])
- supported: Blood pressure panel was Systolic 122 mm[Hg]; Diastolic 78 mm[Hg] on 2026-09-20, and its LOINC code is 85354-9. (missing: [])
- supported: Glucose was 96 mg/dL on 2026-09-19, and its LOINC code is 2345-7. (missing: [])
- supported: Glucose was 104 mg/dL on 2026-09-18, and its LOINC code is 2345-8. (missing: [])

**Source ids:** Observation/obs-hba1c-001, Observation/obs-bp-component-001, Observation/obs-glucose-a, Observation/obs-glucose-b

## c07 — clinician

**Question:** List the patient's recent encounters.

**Answer:** Encounter Ambulatory (code AMB); from 2026-09-20 to 2026-09-20; status finished.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Encounter Ambulatory (code AMB); from 2026-09-20 to 2026-09-20; status finished. (missing: [])

**Source ids:** Encounter/enc-001

## e01 — education

**Question:** Explain the most recent HbA1c value from this record.

**Answer:** Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final.

**Observed state:** grounded | **Case passed:** True

**Claim verdicts:**

- supported: Hemoglobin A1c (LOINC 4548-4) was 7.1 % on 2026-10-01; status final. (missing: [])

**Source ids:** Observation/obs-hba1c-001

