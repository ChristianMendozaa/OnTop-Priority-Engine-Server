import os
import json
import pandas as pd
import numpy as np
from openai import OpenAI
from app.database import supabase
from app.config import get_settings
from typing import List, Dict, Tuple
from datetime import timezone

class PriorityEngine:
    def __init__(self):
        self.settings = get_settings()
        self.client = OpenAI(api_key=self.settings.openai_api_key)
        # Path to anchor_candidates.json (assuming it's in the parent of server directory)
        # server/app/services.py -> ../../anchor_candidates.json
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.anchor_file = os.path.join(base_dir, 'anchor_candidates.json')

    def _get_embeddings(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        # OpenAI text-embedding-3-small supports up to 2048 dimensions, default is 1536.
        # It handles batching but large batches might hit limits. Let's do batching of 100 just in case.
        embeddings = []
        for i in range(0, len(texts), 100):
            batch = texts[i:i+100]
            clean_batch = [t.replace("\n", " ") for t in batch]
            try:
                response = self.client.embeddings.create(input=clean_batch, model="text-embedding-3-small")
                embeddings.extend([d.embedding for d in response.data])
            except Exception as e:
                print(f"Error getting embeddings: {e}")
                # Fallback or raise? For now, raise.
                raise e
        return embeddings

    def _get_embedding(self, text: str) -> List[float]:
        # Helper for single text (used in process_tickets)
        return self._get_embeddings([text])[0] if text else [0.0]*1536

    def upload_anchors(self):
        if not os.path.exists(self.anchor_file):
            raise FileNotFoundError(f"Anchor file not found at {self.anchor_file}")

        with open(self.anchor_file, 'r') as f:
            data = json.load(f)
            groups = data.get('groups', data)

        try:
            # Clear existing anchors - simple delete all
            # Assuming small table for this use case. 
            # If using delete without filter, Supabase might require a policy or specific setup.
            # But earlier debug showed count 0, so maybe it worked or was empty.
            # Using rpc to truncate would be better but let's stick to delete.
            # To delete all rows, we need a condition that matches all.
            # 'id' is distinct from 'null' logic?
            # A common trick is deleting where id is not null.
            supabase.table('ontop_tickets_anchor').delete().neq('metadata->>group', 'NonExistent').execute() # Wait, neq something always true?
            # Correct way to delete all is usually not exposed by simple client without filter for safety.
            # But let's try assuming the table allows it or use a broad filter.
            # Iterate and delete? No.
            # Let's use the 'neq' on id which is uuid.
            # 'id' != '00000000-0000-0000-0000-000000000000' covers all usually generated UUIDs.
            supabase.table('ontop_tickets_anchor').delete().neq('id', '00000000-0000-0000-0000-000000000000').execute()
        except Exception as e:
            print(f"Warning clearing table: {e}")

        all_anchors = []
        texts_to_embed = []
        metadatas = []

        for group, texts in groups.items():
            for text in texts:
                if text:
                    texts_to_embed.append(text)
                    metadatas.append({"group": group})
        
        if texts_to_embed:
            print(f"Embedding {len(texts_to_embed)} anchors...")
            embeddings = self._get_embeddings(texts_to_embed)
            
            for i, text in enumerate(texts_to_embed):
                all_anchors.append({
                    "content": text,
                    "metadata": metadatas[i],
                    "embedding": embeddings[i]
                })

        # Insert in batches
        if all_anchors:
            print(f"Inserting {len(all_anchors)} to Supabase...")
            # Supabase might limit payload size. Batch insert 50.
            for i in range(0, len(all_anchors), 50):
                batch = all_anchors[i:i+50]
                supabase.table('ontop_tickets_anchor').insert(batch).execute()
        
        return len(all_anchors)

    def _check_safety_net(self, text: str) -> bool:
        text_lower = text.lower()
        agent_indicators = [
            "thank you for your patience", "i understand how frustrating", 
            "i understand your frustration", "apologize for the delay",
            "let me provide you", "happy to help"
        ]
        if any(phrase in text_lower for phrase in agent_indicators):
            return False

        panic_triggers = [
            "frustrat", "unacceptable", "disappoint", "ridiculous", 
            "waste of time", "waiting for days", "still waiting",
            "immediate", "urgent", "asap", "emergency", "fail",
            "not working", "error", "unable to", "hello?", "???", "!!!"
        ]
        polite_urgency = [
            "resolve this", "fix this", "update on", "status of",
            "next steps", "timeline", "eager to", "look into"
        ]
        
        if "but" in text_lower or "however" in text_lower:
            negatives = ["still", "issue", "haven't", "hasn't"]
            if any(n in text_lower for n in negatives):
                return True

        if any(t in text_lower for t in panic_triggers): return True
        if any(t in text_lower for t in polite_urgency): return True
        return False

    def _calculate_semantic_urgency(self, target_text: str) -> float:
        if not target_text: return 0.0

        if self._check_safety_net(target_text):
            return 85.0

        msg_vector = self._get_embedding(target_text)
        
        # Call Supabase RPC
        # match_ontop_tickets_anchor(query_embedding, match_count, filter)
        # We need to query for all groups potentially, so we get top N and classify.
        params = {
            "query_embedding": msg_vector,
            "match_count": 20, # Get enough to cover potential matches
            "filter": {} 
        }
        response = supabase.rpc("match_ontop_tickets_anchor", params).execute()
        matches = response.data

        # Organize by group
        group_max_sim = {"URGENT_RISK": 0.0, "POLITE_WAITING": 0.0, "ZOMBIE_SAFE": 0.0, "FAKE_AGENT": 0.0}
        
        for match in matches:
            group = match['metadata'].get('group')
            sim = match['similarity']
            if group in group_max_sim:
                group_max_sim[group] = max(group_max_sim[group], sim)
        
        # Mapped to original keys: RISK, POLITE, IGNORE
        # Original: RISK -> URGENT_RISK
        # Original: POLITE -> POLITE_WAITING
        # Original: IGNORE -> ZOMBIE_SAFE + FAKE_AGENT
        
        risk_sim = group_max_sim["URGENT_RISK"]
        polite_sim = group_max_sim["POLITE_WAITING"]
        ignore_sim = max(group_max_sim["ZOMBIE_SAFE"], group_max_sim["FAKE_AGENT"])

        # Logic from original script
        if risk_sim > 0.60:
            return 50 + ((risk_sim - 0.60) * 100)

        if ignore_sim > risk_sim:
            return 0
            
        if polite_sim > (risk_sim * 1.1):
            return 0
        
        if risk_sim < 0.42:
            return 0
            
        return 50 + ((risk_sim - 0.42) * 100)

    def process_queue(self):
        # Fetch data from Supabase
        tickets = pd.DataFrame(supabase.table('tickets').select('*').execute().data)
        clients = pd.DataFrame(supabase.table('clients').select('*').execute().data)
        history = pd.DataFrame(supabase.table('ticket_history').select('*').execute().data)
        conversations = pd.DataFrame(supabase.table('conversations').select('*').execute().data)

        if tickets.empty:
            return []

        # Convert timestamps
        tickets['created_at'] = pd.to_datetime(tickets['created_at'])
        conversations['sent_at'] = pd.to_datetime(conversations['sent_at'])
        
        open_tickets = tickets[tickets['status'].isin(['open', 'pending'])].copy()
        results = []

        for _, ticket in open_tickets.iterrows():
            t_id = ticket['ticket_id']
            msgs = conversations[conversations['ticket_id'] == t_id].sort_values('sent_at')
            
            if not msgs.empty:
                last_msg_row = msgs.iloc[-1]
                target_text = str(last_msg_row['message_text'])
                
                if last_msg_row['sender_type'] != 'customer':
                    results.append({'ticket_id': t_id, 'final_score': 0, 'last_message_full': target_text})
                    continue
            else:
                target_text = ""

            # Financial
            client_row = clients[clients['client_id'] == ticket['client_id']]
            if not client_row.empty:
                mrr = client_row.iloc[0]['mrr']
                tier_mult = 1.5 if client_row.iloc[0]['account_tier'] == 'enterprise' else 1.0
                fin_score = min(np.log10(mrr + 1) * 5 * tier_mult, 30)
            else:
                fin_score = 0
            
            # Recency
            if not history.empty:
                hist_count = len(history[history['client_id'] == ticket['client_id']])
                rec_score = 15 if hist_count > 5 else 0
            else:
                rec_score = 0
            
            # Ensure we compare using compatible timezones (convert to UTC)
            now_utc = pd.Timestamp.now(timezone.utc)
            if ticket['created_at'].tzinfo is None:
                ticket_created_at = ticket['created_at'].tz_localize(timezone.utc)
            else:
                ticket_created_at = ticket['created_at'].tz_convert(timezone.utc)

            time_score = min((now_utc - ticket_created_at).days, 20)
            
            # AI Score
            ai_score = self._calculate_semantic_urgency(target_text)
            
            total_score = (fin_score + rec_score + time_score + ai_score) if ai_score > 0 else 0
            
            results.append({
                'ticket_id': t_id,
                'final_score': round(total_score, 1),
                'last_message_full': target_text
            })
            
        final_df = pd.DataFrame(results).sort_values('final_score', ascending=False)
        
        # Calculate summary counts
        urgent = len(final_df[final_df['final_score'] > 0])
        ignored = len(final_df[final_df['final_score'] == 0])
        
        return {
            "processed_count": len(final_df),
            "urgent_count": urgent,
            "ignored_count": ignored,
            "results": final_df.to_dict(orient='records')
        }

    def save_results(self, process_response: Dict, audit_response: Tuple[float, List[Dict]] = (None, None)):
        """
        Clears old results and saves new ones to Supabase.
        """
        print("Saving results to Supabase...")
        try:
            # 1. Clear old data (Cascade will delete results)
            # usingneq to delete everything usually requires a condition, 
            # but delete() without filters is blocked by default in Supabase/PostgREST unless allowed.
            # Safe way: Select all IDs and delete them, or use a pseudo-condition.
            # Assuming widely permissive policy for this backend script or use RPC.
            # Ideally: supabase.rpc('clear_processing_data').execute()
            # Fallback: Delete rows where id is not null
            supabase.table('processing_logs').delete().neq('id', '00000000-0000-0000-0000-000000000000').execute()
            
            # 2. Insert Log
            accuracy, audit_log = audit_response
            log_data = {
                "total_tickets": process_response['processed_count'],
                "urgent_count": process_response['urgent_count'],
                "ignored_count": process_response['ignored_count'],
                "audit_accuracy": accuracy,
                "audit_log": audit_log
            }
            log_res = supabase.table('processing_logs').insert(log_data).execute()
            if not log_res.data:
                raise Exception("Failed to insert log")
            
            log_id = log_res.data[0]['id']
            
            # 3. Insert Detailed Results (Batching)
            results = process_response['results']
            batch_size = 100
            for i in range(0, len(results), batch_size):
                batch = results[i:i+batch_size]
                rows = []
                for ticket in batch:
                    # Find audit verdict for this ticket
                    verdict = None
                    reason = None
                    if audit_log:
                        for entry in audit_log:
                            if entry['ticket_id'] == ticket['ticket_id']:
                                verdict = entry['verdict']
                                reason = entry['reason']
                                break
                    
                    rows.append({
                        "log_id": log_id,
                        "ticket_id": ticket['ticket_id'],
                        "final_score": ticket['final_score'],
                        "priority_rank": i + batch.index(ticket) + 1, # Logic rank in list
                        "last_message_full": ticket['last_message_full'],
                        "audit_verdict": verdict,
                        "audit_reason": reason
                    })
                
                supabase.table('processing_results').insert(rows).execute()
                
            print("Results saved successfully.")
            
        except Exception as e:
            print(f"Error saving results: {e}")
            raise e

from groq import Groq

class AuditEngine:
    def __init__(self):
        self.settings = get_settings()
        self.client = Groq(api_key=self.settings.groq_api_key)

    def calculate_precision_at_k(self, tickets: List[Dict], k=30):
        # 1. Select Candidates (Assuming tickets are already sorted/filtered if passed here, or we take top k)
        # The user code takes df.head(k).
        # We ensure we have list of dicts.
        candidates = tickets[:k]
        # simplified representation for prompt
        candidates_for_prompt = [
            {
                "ticket_id": t['ticket_id'],
                "last_message_full": t['last_message_full'],
                "final_score": t['final_score']
            }
            for t in candidates
        ]
        
        print(f"Auditing Top {len(candidates)} tickets with AI Judge...")

        # 2. The Judge's Prompt
        prompt = f"""
        You are a Quality Assurance Auditor. Review these Support Tickets.
        
        CRITERIA FOR 'CORRECT' (True Positive):
        - Customer is waiting, frustrated, asking for help, or reporting a bug.
        
        CRITERIA FOR 'WRONG' (False Positive):
        - Text is from a Support Agent (e.g. "I have checked", "Thank you for patience").
        - Text is a polite closing (e.g. "Thank you", "All good") with no active issue.
        
        TICKETS:
        {json.dumps(candidates_for_prompt)}
        
        OUTPUT JSON ONLY:
        {{
            "results": [
                {{ "ticket_id": "...", "verdict": "CORRECT" or "WRONG", "reason": "short explanation" }}
            ]
        }}
        """
        
        # 3. AI Execution
        try:
            completion = self.client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "system", "content": "Output JSON only."}, {"role": "user", "content": prompt}],
                temperature=0,
                response_format={"type": "json_object"}
            )
            
            # 4. Reliable Calculation
            content = completion.choices[0].message.content
            data = json.loads(content)
            audit_log = data['results']
            
            correct_count = sum(1 for item in audit_log if item['verdict'] == 'CORRECT')
            total_count = len(audit_log)
            
            if total_count == 0:
                return 0.0, []
                
            real_accuracy = (correct_count / total_count) * 100
            
            return real_accuracy, audit_log
            
            
            real_accuracy = (correct_count / total_count) * 100
            
            return real_accuracy, audit_log
            
        except Exception as e:
            print(f"Error parsing AI response: {e}")
            # return 0.0, [] # decided to raise to see errors
            raise e

    def get_ticket_conversation(self, ticket_id: str) -> Dict:
        # 1. Fetch Ticket Info
        ticket_res = supabase.table('tickets').select('*').eq('ticket_id', ticket_id).execute()
        if not ticket_res.data:
            return None
        ticket = ticket_res.data[0]

        # 2. Fetch Client Info
        client_res = supabase.table('clients').select('company_name').eq('client_id', ticket['client_id']).execute()
        client_name = client_res.data[0]['company_name'] if client_res.data else "Unknown Client"

        # 3. Fetch Messages
        msgs_res = supabase.table('conversations').select('*').eq('ticket_id', ticket_id).order('sent_at').execute()
        messages = msgs_res.data

        return {
            "ticket_id": ticket_id,
            "client_name": client_name,
            "status": ticket['status'],
            "messages": [
                {
                    "message_id": m['message_id'],
                    "sender_type": m['sender_type'],
                    "message_text": m['message_text'],
                    "sent_at": m['sent_at']
                } for m in messages
            ]
        }

