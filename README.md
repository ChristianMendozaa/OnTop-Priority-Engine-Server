# OnTop Priority Engine Server

This is a FastAPI-based server designed to process support tickets and identify urgent issues using a combination of heuristic analysis, semantic vector search (OpenAI Embeddings), and AI Auditing (Llama-3).

## Features

- **`POST /process-tickets`**: The core engine. Fetches open tickets, calculates urgency scores, and automatically runs a QA audit on the top results. Updates the database with new scores.
- **`GET /latest-results`**: Retrieves the results of the last processing run instantly (cached in Supabase).
- **`POST /upload-anchors`**: Uploads and vectorizes the "Anchor Candidates" (reference examples of urgent/non-urgent messages) to the Supabase Vector Store.
- **`POST /audit-tickets`**: Standalone endpoint to run the AI Auditor on any list of tickets.

## How It Works

The engine uses a weighted scoring system to prioritize tickets. The final score is a sum of four components:

### 1. Financial Score (Max ~30 points)
Calculated based on the client's Monthly Recurring Revenue (MRR) and account tier.
- **Formula**: `log10(MRR + 1) * 5 * TierMultiplier`
- **Tier Multiplier**: 1.5x for 'Enterprise', 1.0x for others.
- **Logic**: Higher paying clients get higher initial priority.

### 2. Recency Score (0 or 15 points)
Based on the client's ticket history.
- **Logic**: If a client has > 5 past tickets, they get +15 points. This bubbles up active/chatty clients who might be having a recurring issue.

### 3. Time Score (Max 20 points)
Based on how long the ticket has been open.
- **Logic**: +1 point per day open, capped at 20 days. Older tickets slowly gain priority.

### 4. AI Semantic Score (0 to ~100 points)
This is the most critical component. It analyzes the **semantics** of the customer's last message.

1.  **Safety Net (Heuristics)**:
    - **Immediate Priority (Score 85)**: If the message contains "panic triggers" (e.g., "urgent", "emergency", "fail", "waste of time").
    - **Suppression (Score 0)**: If the message is detected as coming from a Support Agent (e.g., "happy to help", "thank you for patience").

2.  **Vector Search (Semantic Similarity)**:
    - The message is converted into a vector using **OpenAI `text-embedding-3-small`**.
    - It is compared against "Anchors" in Supabase (previously uploaded examples of 'Urgent Risk', 'Polite Waiting', 'Fake Agent', etc).
    - **Logic**:
        - It finds the maximum similarity to the 'URGENT_RISK' group.
        - If similarity to 'SAFE' or 'POLITE' groups is higher than 'RISK', the score is suppressed to 0.
        - **Formula**: `50 + ((RiskSimilarity - 0.42) * 100)`
        - This effectively scales semantic matches: a 60% match to a risk anchor gives a base score of ~68, pushing it above financial/time factors alone.

## AI Auditor

After processing, the system automatically sends the Top 30 tickets to **Llama-3-70b (via Groq)**.
- The AI acts as a strict "Quality Assurance Auditor".
- It reviews the text and validates if the ticket is truly urgent ("CORRECT") or a false positive ("WRONG").
- The accuracy score and individual verdicts are saved to the database.

## Data Persistence

All results are automatically validated and persisted to Supabase:
- **`processing_logs`**: Summary of the run (total count, urgent count, audit accuracy).
- **`processing_results`**: Detailed snapshot of every ticket's score and rank for that run.

## Setup & Running

1.  **Install Dependencies**:
    ```bash
    pip install -r requirements.txt
    ```
2.  **Configure Environment**:
    Create a `.env` file with:
    ```
    OPENAI_API_KEY=sk-...
    SUPABASE_URL=https://...
    SUPABASE_SERVICE_ROLE_KEY=...
    GROQ_API_KEY=gsk_...
    ```
3.  **Run Server**:
    ```bash
    uvicorn app.main:app --host 0.0.0.0 --port 8000
    ```
