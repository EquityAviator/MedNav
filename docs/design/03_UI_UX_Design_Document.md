# UI/UX Design Document
## MedNav – UI/UX Design Document (Clinical Interface)

**Document Version:** 1.2  
**Date:** December 2026 (Updated 2026-12-15)  
**Design Philosophy:** Clinical-grade · Trustworthy · Transparent · Efficient · Not a generic AI chatbot

---

## 1. Design Vision and Principles

This interface is a **professional clinical software surface**, not a consumer chatbot. It is designed so that a clinician, medical student, or researcher can trust what they see and understand how the system reached its answer.

### Core Design Principles
1. **Clinical Trust First**  
   Every answer must be accompanied by clear sources. Intermediate reasoning is available but never forced on the busy clinician.

2. **Cognitive Efficiency**  
   Minimize the number of interactions required for a typical query. Persistent patient context removes repeated work.

3. **Transparency by Design**  
   The system shows *what* it is doing and *where* the data is coming from through a live data-flow visualization and expandable step timeline.

4. **Persona-Aware Density**  
   Clinical mode is calm and sparse. Education and Debug modes reveal more information without changing the underlying layout.

5. **Calm Professional Aesthetic**  
   Medical software visual language: restrained color, excellent typography, clear hierarchy, generous but purposeful whitespace.

6. **Domain Specificity**  
   The interface reflects the actual multi-step medical navigation process (manifest → relevant resources → facts → synthesis) rather than a generic “thinking…” spinner.

---

## 2. Personas and Primary Journeys

### 2.1 Clinician / Doctor
**Goal:** Get a reliable answer quickly with clear sources.  
**Journey:** Select patient → Type or select question → Read answer + sources → Done.  
**UI Implications:** Clinical mode by default. Progress is visible but collapsed. Data-flow animation is subtle. Sources are prominent.

### 2.2 Medical Student / Trainee
**Goal:** Understand how the agent reasons over real (synthetic) records.  
**Journey:** Same as clinician + expand every step + inspect intermediate facts.  
**UI Implications:** Education mode shows expanded timeline and intermediate summaries by default.

### 2.3 Clinical Researcher
**Goal:** Reproducible, exportable, transparent results.  
**Journey:** Select patient → Run query → Export full trace.  
**UI Implications:** Easy export, consistent layout, ability to see exact sources and steps.

### 2.4 Developer / Builder
**Goal:** Debug, extend, and test different models.  
**Journey:** Configure endpoint → Run queries → Inspect tool calls, prompts, timings.  
**UI Implications:** Full Debug mode with raw data, token counts, and configuration panel.

---

## 3. Information Architecture and Layout

### Primary Desktop Layout (1440px+)

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│  Header Bar                                                                      │
│  Logo | App Name | Patient Selector | Mode Switcher | Settings | Export          │
├────────────────────────────┬─────────────────────────────────────────────────────┤
│                            │                                                     │
│  LEFT PANEL                │  MAIN WORK AREA                                     │
│  (Patient Context)         │                                                     │
│  Width ~320px              │  1. Query Input (prominent)                         │
│                            │  2. Data Flow Visualization (animated)              │
│  - Patient ID / Name       │  3. Agent Progress Timeline (collapsible)           │
│  - Age / Sex               │  4. Final Answer Card                               │
│  - Key Conditions          │  5. Sources Panel                                   │
│  - Allergies (if present)  │                                                     │
│  - Recent Encounters       │                                                     │
│  - Clear / Change Patient  │                                                     │
│                            │                                                     │
└────────────────────────────┴─────────────────────────────────────────────────────┘
```

### Mobile / Tablet
The left panel collapses into a drawer. The data-flow visualization becomes a compact horizontal indicator. Answer and sources remain the focus.

---

## 4. Key Screens and Components (Detailed)

### 4.1 Header
- Application name + subtle medical icon
- Patient selector (searchable dropdown or modal)
- Mode segmented control: Clinical | Education | Debug
- Settings (gear) and Export buttons

### 4.2 Patient Context Panel (Persistent)
Clean card-style panel:
- Primary identity (Name / ID)
- Demographics line
- Condition chips or short list
- Allergy indicators (if any)
- “Change Patient” and “Clear Session” actions

This panel never disappears while a patient is selected. It is the clinical anchor of the interface.

### 4.3 Query Input
Large, focused textarea or input with:
- Placeholder examples relevant to medical record navigation
- “Ask” primary button
- Optional suggested questions based on the current patient’s manifest (future enhancement)

### 4.4 Data Flow Visualization (Signature Feature)
Inspired by the official Google EHR Navigator demo’s ArrowFlow animations.

**Visual Concept:**
- Two main nodes: “Local FHIR EHR” and “MedGemma 2”
- Animated packets / arrows that light up and move according to the current agent step
- Direction indicators:
  - FHIR → Model (when retrieving data)
  - Model → FHIR (when deciding what to fetch)
  - Model → Answer (when synthesizing)
- Subtle, professional motion (not playful or gaming-like)
- Updates in real time via streaming events from the backend

This component is one of the strongest differentiators from generic AI chat interfaces.

### 4.5 Agent Progress Timeline
Vertical or horizontal step list:
- Manifest retrieved
- Relevant resources identified
- Resource X retrieved + summarized
- Resource Y retrieved + summarized
- Final synthesis complete

In Clinical mode the timeline is collapsed by default.  
In Education and Debug modes it is expanded.  
Each step can be expanded to show the intermediate fact summary.

### 4.6 Final Answer Card
- Clear typography
- Direct clinical answer
- Key findings highlighted if appropriate
- “Based on the following sources” section immediately below or beside

### 4.7 Sources Panel
List of sources used:
- Resource type (Observation, Condition, MedicationRequest, etc.)
- Resource ID
- Short human-readable label when available
- Optional deep link or expandable raw FHIR snippet (Debug mode)

### 4.8 Settings Modal
- LLM Base URL
- API Key (optional, password-style field)
- Model Name
- Temperature / Max Tokens
- FHIR Base URL
- Test Connection buttons
- Save / Reset

---

## 5. Visual Design System

### Color Palette (Clinical)
- Primary: Deep clinical blue (`#0A4D68` or similar professional medical blue)
- Accent: Soft teal for interactive elements and successful flow states
- Neutrals: Cool grays and off-whites
- Semantic: Restrained success green, warning amber, error red
- Dark mode: Fully supported with adjusted clinical palette (not pure black)

### Typography
- UI: Inter or Source Sans 3
- Long clinical answers: Slightly larger, highly readable size with comfortable line height
- Avoid decorative or playful fonts

### Spacing and Density
- Clinical mode: More breathing room
- Education/Debug: Information denser but still organized
- Consistent 4/8/12/16/24px spacing scale

### Motion
- Data-flow animation: Smooth, purposeful, 300–600ms transitions
- Respect `prefers-reduced-motion`
- No continuous distracting loops

### Icons
Simple, medical-appropriate line icons (Lucide or similar). Avoid cartoonish or overly colorful icons.

---

## 6. Interaction Patterns

- **Streaming updates**: Progress and animation update live as the agent works.
- **Progressive disclosure**: Intermediate details are available but not forced.
- **Mode switching**: Instantly changes information density without changing the overall layout.
- **Error states**: Clear, calm messages with recovery actions (retry, check connection, change model).
- **Empty states**: Helpful guidance when no patient is selected or no query has been run.

---

## 7. Accessibility
- WCAG 2.1 AA target
- Full keyboard navigation
- Proper focus management
- Sufficient color contrast
- Screen-reader friendly labels for the data-flow visualization and progress steps
- Support for reduced motion

---

## 8. Unique Differentiators vs Generic AI Chat
1. Persistent clinical Patient Context panel
2. Explicit multi-step medical navigation timeline (not generic “thinking”)
3. High-quality animated data-flow visualization between EHR and model
4. Mode system that changes density for different professional users
5. Sources that map directly to FHIR resource types and IDs
6. Professional medical software aesthetic and interaction model

---

## 9. Implementation Notes for Frontend Team
- Use Framer Motion for the data-flow component
- Consume Server-Sent Events (or WebSocket) from the FastAPI backend for live updates
- Keep the Patient Context panel in a layout that does not re-render the entire page on every agent step
- Design the Answer Card and Sources so they remain readable when intermediate steps are expanded

---



### Settings Modal (LLM Provider) – Expanded Specification

**LLM Provider section:**
- **Provider preset** (dropdown): None (custom) | LM Studio | Ollama | vLLM | Unsloth | llama.cpp server | OpenAI | Custom

  Selecting a preset auto-fills `base_url` and API-key requirements:

  | Preset | Default base_url | API key | Model identifier example |
  |---|---|---|---|
  | LM Studio | `http://localhost:1234/v1` | not required | `medgemma-2-e4b` |
  | Ollama | `http://localhost:11434/v1` | not required | `medgemma2:e4b` |
  | vLLM | `http://localhost:8000/v1` | not required | `google/medgemma-2-e4b` |
  | Unsloth | `http://localhost:8888/v1` | not required | `unsloth/medgemma-2-e4b` |
  | llama.cpp server | `http://localhost:8080/v1` | not required | `medgemma-2-e4b` |
  | OpenAI | `https://api.openai.com/v1` | required | `gpt-4o-mini` (comparison only) |
  | Custom | empty | optional | user-entered |

- **Base URL** (text field, populated by preset, editable)
- **API Key** (password field, shown only for providers that require it)
- **Model name** (text field)
- **Temperature** (slider, default 0.4, recommended range 0.2–0.5 for tool calling)
- **Max tokens** (number field, default 2048)
- **Test Connection** button → runs the startup capability probe and displays:
  - API reachable: ✓ / ✗
  - Structured tool calls: ✓ / ✗
  - Text fallback tool calls: ✓ / ✗
  - Resolved backend label: `lm_studio` / `ollama` / `custom`
- **Save** / **Reset** buttons


**End of UI/UX Design Document**
