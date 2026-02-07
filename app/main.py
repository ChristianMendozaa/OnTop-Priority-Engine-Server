from fastapi import FastAPI, HTTPException
from app.services import PriorityEngine, AuditEngine
from app.models import AnchorUploadResponse, ProcessTicketsResponse, AuditRequest, AuditResponse

app = FastAPI(title="Ontop Priority Engine", version="1.0.0")

@app.post("/upload-anchors", response_model=AnchorUploadResponse)
def upload_anchors():
    engine = PriorityEngine()
    try:
        count = engine.upload_anchors()
        return AnchorUploadResponse(
            message="Anchors uploaded successfully",
            anchors_count=count
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/process-tickets", response_model=ProcessTicketsResponse)
def process_tickets():
    priority_engine = PriorityEngine()
    audit_engine = AuditEngine()
    try:
        # 1. Process Tickets
        results = priority_engine.process_queue()
        
        # 2. Run Audit on Top 30
        top_results = results['results'] # List of dicts
        accuracy, audit_log = audit_engine.calculate_precision_at_k(top_results, k=30)
        
        # 3. Merge Response
        results['audit_accuracy'] = accuracy
        results['audit_log'] = audit_log
        
        # 4. Save to Supabase
        priority_engine.save_results(results, (accuracy, audit_log))
        
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/audit-tickets", response_model=AuditResponse)
def audit_tickets(request: AuditRequest):
    engine = AuditEngine()
    try:
        # Convert Pydantic models to dicts for the engine
        tickets_data = [t.model_dump() for t in request.tickets]
        accuracy, audit_log = engine.calculate_precision_at_k(tickets_data, k=request.k)
        
        return AuditResponse(
            accuracy_score=accuracy,
            audit_log=audit_log
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/latest-results", response_model=ProcessTicketsResponse)
def get_latest_results():
    try:
        from app.database import supabase
        
        # 1. Get latest log
        log_res = supabase.table('processing_logs').select("*").order('created_at', desc=True).limit(1).execute()
        if not log_res.data:
            return ProcessTicketsResponse(
                processed_count=0, urgent_count=0, ignored_count=0, results=[], audit_accuracy=None, audit_log=None
            )
        
        log = log_res.data[0]
        
        # 2. Get details
        results_res = supabase.table('processing_results').select("*").eq('log_id', log['id']).order('priority_rank').execute()
        results_data = results_res.data
        
        # 3. Map to response model
        mapped_results = []
        for r in results_data:
            mapped_results.append({
                "ticket_id": r['ticket_id'],
                "final_score": r['final_score'],
                "last_message_full": r['last_message_full']
            })
            
        return ProcessTicketsResponse(
            processed_count=log['total_tickets'],
            urgent_count=log['urgent_count'],
            ignored_count=log['ignored_count'],
            results=mapped_results,
            audit_accuracy=log['audit_accuracy'],
            audit_log=log['audit_log']
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
