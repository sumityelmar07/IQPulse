# Enterprise Architectural Research: SSO, Scalability, and Robustness for IQPULSE (DrawLogAI)

**Document Version:** 2.0  
**Target Platform:** IQPULSE / Atlas Copco DrawLogAI  
**Audience:** System Architects, Engineering Leads, IT Infrastructure & DevOps  

---

## Executive Summary

The **IQPULSE (DrawLogAI)** system provides an end-to-end digital workflow for engineering drawing audits, CAD quality control (CAD-Q), and automated markup parsing with AI-assisted classification. The current implementation consists of an **Angular 16 Single Page Application (SPA)**, a **Python Flask 3.1 REST API** running via Waitress WSGI on a single on-premise Windows Virtual Machine (`10.91.17.78`), and a **MySQL 8.0** relational database.

While the system successfully addresses the core business need—digitizing drawing markup logs and categorizing feedback into standard CAD-Q error codes ($P1$–$P70$)—the current technical implementation faces critical enterprise constraints:
1. **Single Sign-On (SSO) & Security:** The application relies on local database credentials with client-side Angular route guards and browser `sessionStorage`. The Flask API backend executes all routes without validating bearer tokens, session cookies, or user identity, leaving all data endpoints vulnerable to direct API exploitation.
2. **Scalability:** The architecture is tightly coupled to a single VM. Database connections are re-instantiated on every HTTP request with a 10-retry/30-second blocking loop; drawing PDFs are stored directly as `LONGBLOB`s in MySQL; canvas annotations are stored on local server disk; and CPU-intensive PDF parsing, OCR, and AI inference run synchronously within request threads.
3. **Robustness & High Availability:** The system lacks connection pooling, circuit breakers, decoupled background workers, unified liveness/readiness probes, and automated disaster recovery, presenting a single point of failure (SPOF).

This research report outlines the concrete enterprise transformation path across **SSO**, **Scalability**, and **Robustness**.

```
+---------------------------------------------------------------------------------------------------+
|                                      IQPULSE Target Architecture                                  |
+---------------------------------------------------------------------------------------------------+
|                                                                                                   |
|  [ Client Browser: Angular SPA ]                                                                 |
|         |                                                                                         |
|         | 1. OIDC Auth Code + PKCE                                                                |
|         v                                                                                         |
|  [ Microsoft Entra ID / IdP ] <-------------------+ (Token Validation / JWKS)                     |
|         |                                         |                                               |
|         | 2. Bearer JWT Access Token              |                                               |
|         v                                         |                                               |
|  [ Reverse Proxy / Load Balancer (IIS ARR / NGINX / F5) ]                                         |
|         |                                                                                         |
|         +---------------------------+---------------------------+                                 |
|         |                           |                           |                                 |
|         v                           v                           v                                 |
|  [ Flask Node 1 (Stateless) ] [ Flask Node 2 (Stateless) ] [ Flask Node N (Stateless) ]           |
|         |                                   |                           |                         |
|         +-----------------------------------+---------------------------+                         |
|         |                                   |                           |                         |
|         v                                   v                           v                                 |
|  [ Database Pool ]                  [ Async Queue ]              [ Storage Layer ]                |
|  MySQL Cluster                      Redis / RabbitMQ             Enterprise S3 Object Store       |
|  (App Data, Audit, Roles)           (Batch, OCR, Ollama AI)      (PDF Drawings, Annotations)      |
|                                                                                                   |
+---------------------------------------------------------------------------------------------------+
```

---

## 1. Enterprise Single Sign-On (SSO) Architecture

### 1.1 Current State Vulnerability Audit

Inspection of [`app.py`](../backend/Atlashost/app.py), [`auth.service.ts`](../frontend/src/app/auth.service.ts), and [`auth.interceptor.ts`](../frontend/src/app/auth.interceptor.ts) reveals the following security profile:

```
[ Angular SPA ]                                               [ Flask API Backend ]
      |                                                                 |
      | 1. POST /admin-login (emp_id, plaintext password)               |
      |---------------------------------------------------------------->|
      |                                                                 |-- Verify bcrypt hash in MySQL
      | 2. 200 OK: { success: true, access_type: "Employee", ... }      |
      |<----------------------------------------------------------------|
      |                                                                 |
      |-- Stores { username, accessType, loginTime } in sessionStorage  |
      |                                                                 |
      | 3. Subsequent API calls (GET /fetch-all-employees, etc.)        |
      |    Interceptor checks only: (now - loginTime < 8 hours)         |
      |    NO Bearer Token or Session Cookie is attached!               |
      |---------------------------------------------------------------->|
                                                                        |-- Executes query anonymously!
                                                                        |   NO token check or auth guard.
```

- **Zero Server-Side Access Control:** Flask endpoints do not inspect authorization headers, cookies, or cryptographic signatures. Any client or internal network actor can invoke sensitive mutations directly (e.g., `DELETE /delete-employee/<id>`, `POST /submit-batch`, `POST /api/cadq-checklist`) using tools like `curl` without logging in.
- **Client-Side State Tampering:** A user can modify `sessionStorage.getItem('session')` via browser DevTools, elevating `accessType` from `"Employee"` to `"HR"`, bypassing the Angular `AuthGuard`.
- **Identity Isolation:** Users must remember local passwords. Offboarded employees remain active in the local database unless manually disabled via the admin UI.

---

### 1.2 Recommended Architecture: OpenID Connect (OIDC) with OAuth 2.0

For Atlas Copco's enterprise environment, integration should be established with **Microsoft Entra ID (formerly Azure Active Directory)** or a corporate SAML 2.0 / OIDC provider.

#### Chosen Protocol Flow: Authorization Code Flow with PKCE (RFC 7636)
Public Single Page Applications cannot securely store client secrets. The industry standard pattern for Angular SPAs accessing a REST API is **Authorization Code Flow with Proof Key for Code Exchange (PKCE)**.

```mermaid
sequenceDiagram
    autonumber
    actor User as Employee / Reviewer
    participant SPA as Angular SPA (MSAL)
    participant IdP as Microsoft Entra ID
    participant API as Flask Backend API
    participant DB as MySQL Database

    User->>SPA: Access IQPULSE Portal
    SPA->>IdP: Redirect to Entra ID Login (/authorize + code_challenge)
    User->>IdP: Corporate MFA & Credentials
    IdP-->>SPA: Redirect with Auth Code
    SPA->>IdP: Exchange Auth Code + code_verifier (/token)
    IdP-->>SPA: Return ID Token & JWT Access Token (Audience: api://iqpulse)

    User->>SPA: Perform Action (e.g., Fetch Drawings)
    SPA->>API: GET /api/drawings (Authorization: Bearer <JWT>)
    Note over API: Middleware validates JWT signature via Entra ID JWKS<br/>Checks aud, iss, exp, and role claims
    API->>DB: Query filtered by user permissions
    DB-->>API: Result set
    API-->>SPA: 200 OK (JSON payload)
```

---

### 1.3 Implementation Blueprint

#### A. Angular Frontend Integration (`@azure/msal-angular`)
Replace local `sessionStorage` management with the official Microsoft Authentication Library:

```typescript
// auth-config.ts
import { LogLevel, Configuration, BrowserCacheLocation } from '@azure/msal-browser';

export const msalConfig: Configuration = {
  auth: {
    clientId: 'YOUR_ENTRA_APP_CLIENT_ID',
    authority: 'https://login.microsoftonline.com/YOUR_TENANT_ID',
    redirectUri: window.location.origin + '/',
    postLogoutRedirectUri: window.location.origin + '/login',
    navigateToLoginRequestUrl: true
  },
  cache: {
    cacheLocation: BrowserCacheLocation.SessionStorage,
    storeAuthStateInCookie: false
  }
};

export const protectedResources = {
  iqpulseApi: {
    endpoint: '/api/*',
    scopes: ['api://iqpulse-backend/Access.All']
  }
};
```

Configure `MsalInterceptor` in `app.module.ts` to automatically attach the bearer token to all outgoing requests matching protected routes.

#### B. Flask Backend Token Validation Middleware
Implement a lightweight, high-performance JWT validation decorator using `cryptography` and `PyJWT` with key caching:

```python
# auth_middleware.py
import functools
import jwt
from jwt import PyJWKClient
from flask import request, jsonify, g
import os

TENANT_ID = os.getenv("AZURE_TENANT_ID")
CLIENT_ID = os.getenv("AZURE_API_AUDIENCE", "api://iqpulse-backend")
JWKS_URL = f"https://login.microsoftonline.com/{TENANT_ID}/discovery/v2.0/keys"
jwks_client = PyJWKClient(JWKS_URL, cache_keys=True, max_cached_keys=10)

def require_auth(allowed_roles=None):
    def decorator(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", None)
            if not auth_header or not auth_header.startswith("Bearer "):
                return jsonify({"error": "Unauthorized", "message": "Missing Bearer token"}), 401

            token = auth_header.split(" ")[1]
            try:
                signing_key = jwks_client.get_signing_key_from_jwt(token)
                decoded = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=["RS256"],
                    audience=CLIENT_ID,
                    issuer=f"https://login.microsoftonline.com/{TENANT_ID}/v2.0"
                )
                g.current_user = decoded
            except jwt.ExpiredSignatureError:
                return jsonify({"error": "Unauthorized", "message": "Token expired"}), 401
            except jwt.InvalidTokenError as e:
                return jsonify({"error": "Unauthorized", "message": f"Invalid token: {str(e)}"}), 401

            # Role-Based Access Control (RBAC)
            if allowed_roles:
                user_roles = decoded.get("roles", [])
                if not any(role in allowed_roles for role in user_roles):
                    return jsonify({"error": "Forbidden", "message": "Insufficient permissions"}), 403

            return f(*args, **kwargs)
        return wrapper
    return decorator
```

#### C. Role Mapping and Entra ID App Roles
In the Microsoft Entra ID App Registration manifest, define enterprise roles:
- `DrawLogAI.Admin`: Quality leaders, HR admins (full system configuration, CADQ checklist editing).
- `DrawLogAI.Reviewer`: Senior CAD reviewers, auditors (annotate, stamp, approve/reject drawings).
- `DrawLogAI.Employee`: Drafters, CAD engineers (submit batches, view feedback).

Assign these App Roles to existing Corporate Active Directory security groups. When an employee signs in, their token automatically contains `roles: ["DrawLogAI.Employee"]`.

#### D. Break-Glass Procedure
Maintain an isolated, audited secondary break-glass account for critical on-premise access during wide-area network or identity provider outages. This account must utilize high-entropy credentials, store secrets in a physical hardware vault, and trigger immediate SMS/email alerts upon login.

---

## 2. Scalability Architecture & Engineering

### 2.1 Current Bottlenecks & Scale Ceilings

| Component | Current Implementation | Bottleneck / Failure Mode |
| :--- | :--- | :--- |
| **Database Connections** | `connect_to_db()` creates a new `pymysql.connect` on every request via `@app.before_request`. Includes a 10-retry loop sleeping 3s. | High connection churn. If MySQL latency spikes or the server restarts, every worker thread blocks for up to **30 seconds**. With Waitress's default threads, 10 concurrent requests can freeze the entire application. |
| **Binary Drawing Storage** | Drawing PDFs are stored in MySQL as `LONGBLOB` in the `drawing_files` table (`file_data` column). | Massive database bloating. A batch of 50 drawings (each 20MB) adds 1GB directly into MySQL. This degrades InnoDB buffer pool efficiency, increases disk I/O, and causes backup/restore operations to take hours. |
| **Local File State** | Canvas annotations are stored as JSON files in `uploads/annotations/` on local disk. | Prevents horizontal scaling. If multiple Flask instances or VMs are introduced behind a load balancer, instances cannot read annotations saved on peer nodes without shared network storage. |
| **Synchronous Processing** | Drawing upload, OCR text extraction, CAD error classification, and SMTP email sending run directly inside the HTTP request. | HTTP request timeouts. Uploading 20 drawings forces the user to wait up to 60+ seconds while the server processes files sequentially on the WSGI thread. |
| **AI Inference Overhead** | `ollama_classifier.py` and TF-IDF models execute on the application server process. | Heavy CPU/VRAM consumption during simultaneous reviews throttles interactive API responses. |

---

### 2.2 Scalability Roadmap: Decoupled State & Asynchronous Execution

```mermaid
graph TD
    subgraph Ingestion Layer
        UI[Angular Client] -->|HTTPS POST| LB[Load Balancer]
        LB --> API1[Flask API Node 1]
        LB --> API2[Flask API Node 2]
    end

    subgraph Storage & Caching
        API1 -->|Metadata / Auth| DB[(MySQL 8.0 Primary)]
        API2 -->|Metadata / Auth| DB
        API1 -->|Direct Upload / Fetch| S3[(MinIO / S3 Object Storage)]
        API2 -->|Direct Upload / Fetch| S3
    end

    subgraph Asynchronous Task Queue
        API1 -->|Push Job| Redis[(Redis Broker)]
        API2 -->|Push Job| Redis
        Redis --> Worker1[Celery Worker: PDF & OCR]
        Redis --> Worker2[Celery Worker: Ollama AI]
        Worker1 --> S3
        Worker2 --> DB
    end
```

#### 1. High-Performance Database Connection Pooling
Eliminate per-request connection instantiation by utilizing **SQLAlchemy QueuePool** or **DBUtils PooledDB**. 

```python
# db_pool.py
from dbutils.pooled_db import PooledDB
import pymysql
import os

pool = PooledDB(
    creator=pymysql,
    maxconnections=50,       # Maximum connections in pool
    mincached=5,             # Initial idle connections
    maxcached=20,            # Max idle connections
    maxshared=0,             # Connections are not shared across threads
    blocking=True,           # Wait for connection if pool exhausted
    maxusage=None,           # Reuse connection indefinitely
    ping=7,                  # Ping check before use (1: always, 2: on cursor, 4: on execute)
    host=os.getenv("DB_HOST", "localhost"),
    user=os.getenv("DB_USER", "root"),
    password=os.getenv("DB_PASSWORD", ""),
    database=os.getenv("DB_NAME", "atlascopco_drawing_db"),
    charset='utf8mb4',
    autocommit=False,
    connect_timeout=3
)

def get_db():
    return pool.connection()
```
*Impact:* Reduces connection latency from ~15ms per request to <0.5ms; eliminates TCP socket exhaustion (`TIME_WAIT`).

#### 2. Storage Decoupling (S3 / MinIO Object Storage)
Migrate drawing binaries and annotation JSON files off MySQL and local disks into an S3-compatible Object Storage service (e.g., self-hosted **MinIO** or **Azure Blob Storage**).

- **Database Table Mutation:**
  Replace `drawing_files.file_data (LONGBLOB)` with `storage_key VARCHAR(512)` and `storage_bucket VARCHAR(64)`.
- **Pre-Signed URLs:**
  Instead of streaming drawing binaries through Flask memory, the client requests a pre-signed URL from Flask (`GET /api/drawings/<id>/presigned-download`) and fetches directly from the object store. This frees API workers from large data transfers.

#### 3. Asynchronous Worker Architecture (Celery + Redis)
Decouple time-consuming operations from interactive API endpoints:

```python
# tasks.py (Celery)
from celery import Celery
import fitz # PyMuPDF
from ollama_classifier import classify_cad_comment
import os

celery_app = Celery('drawlog_tasks', broker=os.getenv('REDIS_URL', 'redis://localhost:6379/0'))

@celery_app.task(bind=True, max_retries=3)
def process_batch_drawings_task(self, batch_id, drawing_records):
    """Parses PDF markups, classifies comments, and updates MySQL in background."""
    for record in drawing_records:
        pdf_bytes = fetch_from_storage(record['storage_key'])
        extracted_comments = extract_pdf_annotations(pdf_bytes)
        
        for comment in extracted_comments:
            predicted_code = classify_cad_comment(comment['text'])
            save_error_log(record['drawing_id'], predicted_code, comment)
            
    notify_batch_completion(batch_id)
```

Interactive API route behavior:
- `POST /submit-batch` writes file references to Object Storage, pushes `batch_id` to Redis, and returns `202 Accepted` with a job ID in under **200ms**.
- Angular monitors progress via lightweight polling or a Server-Sent Events (SSE) stream (`/api/jobs/<job_id>/status`).

---

## 3. Robustness, Fault Tolerance & High Availability

### 3.1 Failure Modes and Mitigations

```
+-----------------------------------+-----------------------------------+-----------------------------------+
| Failure Domain                    | Risk / Vulnerability              | Enterprise Mitigation Strategy    |
+-----------------------------------+-----------------------------------+-----------------------------------+
| 1. AI Inference Downtime          | Ollama service crashes or GPU     | Dual-tier circuit breaker:        |
|                                   | runs out of memory (OOM).         | Fall back to TF-IDF classifier    |
|                                   | Request hangs indefinitely.       | within 800ms timeout budget.      |
+-----------------------------------+-----------------------------------+-----------------------------------+
| 2. Unbounded Memory Allocation    | Large PDF batch uploads trigger   | Enforce Flask MAX_CONTENT_LENGTH, |
|                                   | MemoryError in PyMuPDF/Waitress.  | chunked streaming, and magic-byte |
|                                   |                                   | file verification (%PDF-).        |
+-----------------------------------+-----------------------------------+-----------------------------------+
| 3. Partial Batch Failure          | Network failure midway through    | Atomic multi-table database       |
|                                   | inserting 10 drawings. Leaves     | transactions with idempotency     |
|                                   | orphaned drawing records.         | keys (X-Idempotency-Key).         |
+-----------------------------------+-----------------------------------+-----------------------------------+
| 4. Database Unavailability        | Connection retry loop freezes all | Fast-fail circuit breaker.        |
|                                   | worker threads for 30s.           | Return RFC 7807 503 Service       |
|                                   |                                   | Unavailable within 2 seconds.     |
+-----------------------------------+-----------------------------------+-----------------------------------+
```

---

### 3.2 Health Check Probes (Liveness & Readiness)

Split system checks into distinct Kubernetes/Load-Balancer compatible endpoints:

```python
# health.py
from flask import jsonify
import logging

logger = logging.getLogger(__name__)

@app.route('/health/liveness', methods=['GET'])
def liveness():
    """Confirms the Python process is responsive."""
    return jsonify({"status": "UP"}), 200

@app.route('/health/readiness', methods=['GET'])
def readiness():
    """Validates that all critical downstream dependencies are healthy."""
    checks = {
        "database": False,
        "object_storage": False,
        "ai_model": False
    }
    
    # 1. Database Check
    try:
        with pool.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1")
                checks["database"] = True
    except Exception as e:
        logger.error(f"Readiness check failed - Database: {e}")

    # 2. Object Storage Check
    try:
        checks["object_storage"] = s3_client.check_bucket_exists()
    except Exception as e:
        logger.error(f"Readiness check failed - S3: {e}")

    # 3. AI Model Check (Memory presence)
    checks["ai_model"] = model is not None and tfidf_vectorizer is not None

    all_ready = all(checks.values())
    status_code = 200 if all_ready else 503
    return jsonify({
        "status": "READY" if all_ready else "NOT_READY",
        "dependencies": checks
    }), status_code
```

---

### 3.3 Disaster Recovery & Backup Engineering

To meet enterprise service objectives (**RTO < 30 minutes**, **RPO < 1 hour**):

1. **Transactional Data (MySQL):**
   - Enable **Binary Logging (`log_bin = ON`)** with retention of 7 days to facilitate Point-In-Time Recovery (PITR).
   - Automated nightly logical dump (`mysqldump --single-transaction --quick --routines`) shipped to encrypted external backup storage.
   - Elimination of PDF `LONGBLOB`s reduces database backup dump time from ~45 minutes to < 60 seconds.
2. **Binary Documents (Object Storage):**
   - Enable bucket versioning and object lifecycle policies in MinIO / S3.
   - Synchronize drawing buckets to secondary storage or an enterprise cold tier with immutability flags (WORM - Write Once, Read Many).
3. **Application State:**
   - Eliminate server-local mutable state. All runtime configuration is driven strictly by environment variables (`.env`).
   - Treat VM instances as disposable (infrastructure as code).

---

### 3.4 Enterprise Observability & Telemetry

Replace passive text files and Windows Event Viewer logs with an active observability stack:

- **Structured JSON Logging:** Emit structured log lines containing `timestamp`, `level`, `trace_id`, `user_id`, `route`, `status_code`, and `duration_ms`.
- **Distributed Tracing:** Inject OpenTelemetry instrumentation to trace request execution times across Angular, IIS ARR, Flask, MySQL, and background Celery tasks.
- **Metrics Exporter:** Expose Prometheus metrics at `/metrics` to track:
  - HTTP request latency percentiles ($p_{50}$, $p_{95}$, $p_{99}$).
  - Database pool saturation (active vs. idle connections).
  - Background queue latency and failed task counts.
  - CAD-Q classification confidence distribution.

---

## 4. Phased Implementation Roadmap

```
+---------------------------------------------------------------------------------------------------------+
| Milestone              Scope & Deliverables                                             Risk     Target |
+---------------------------------------------------------------------------------------------------------+
| Phase 0: Quick Wins    - Replace per-request DB connection with Connection Pooling.     Low      Week 1 |
| (Stability Baseline)   - Add Flask MAX_CONTENT_LENGTH and upload validation.                    
|                        - Eliminate 10-retry 30-second blocking sleep loop.                              
+---------------------------------------------------------------------------------------------------------+
| Phase 1: SSO & Security- Register Entra ID App Registrations (Frontend & Backend).      Medium   Week 2-3
|                        - Implement MSAL in Angular & JWT bearer interceptor.                            
|                        - Implement Flask token validation middleware & RBAC.                            
|                        - Deprecate local password login & enforce HTTPS.                                
+---------------------------------------------------------------------------------------------------------+
| Phase 2: Decoupled     - Stand up MinIO or Azure Blob Storage.                          Medium   Week 4-5
| Storage & Async Queue  - Migrate drawing BLOBs & local annotations to Object Storage.                   
|                        - Deploy Redis & Celery for asynchronous drawing batch processing.                
|                        - Implement Ollama / TF-IDF circuit breaker fallback.                            
+---------------------------------------------------------------------------------------------------------+
| Phase 3: Scale-Out &   - Provision 2nd Flask instance behind Load Balancer.             High     Week 6-7
| High Availability      - Implement liveness/readiness probes.                                           
|                        - Automate MySQL binary logging & PITR backup verification.                      
|                        - Execute end-to-end load testing (100 concurrent reviewers).                    
+---------------------------------------------------------------------------------------------------------+
```

---

## 5. Architectural Decision Records (ADRs) Summary

| Decision Area | Chosen Standard | Rationale | Alternatives Considered & Rejected |
| :--- | :--- | :--- | :--- |
| **SSO Protocol** | **OIDC + OAuth 2.0 (Auth Code + PKCE)** | Complies with Microsoft and NIST SP 800-63B standards for single-page applications. Avoids exposing client secrets. | **SAML 2.0:** Heavy XML payloads, poor fit for REST APIs. **Implicit Flow:** Deprecated due to token leakage in URLs. |
| **API Auth Model** | **Stateless Bearer JWT Validation** | Allows horizontal scaling of API nodes without shared session memory; validates against cached IdP public keys. | **Server Sessions:** Requires Redis session store and sticky load balancing. |
| **Binary Storage** | **S3-Compatible Object Store** | Keeps database lightweight, scales independently, enables pre-signed URL downloads, and streamlines backups. | **Filesystem UNC / SMB Share:** Prone to locking issues and SMB protocol overhead across Linux/Windows. |
| **Database Pool** | **DBUtils / SQLAlchemy Pool** | Reuses TCP connections, eliminates socket exhaustion, and shields MySQL from burst connection spikes. | **Per-Request Connect:** Current mechanism; causes worker starvation and high latency. |
| **Heavy Processing** | **Celery + Redis Background Queue** | Removes PDF parsing, OCR, and AI inference from the HTTP request cycle, keeping UI response times under 200ms. | **Threading in Flask:** Unreliable, process restarts lose jobs, cannot distribute across nodes. |

---

## Sources and Regulatory References

1. **Microsoft Identity Platform:** [Application types for the Microsoft identity platform](https://learn.microsoft.com/en-us/entra/identity-platform/v2-app-types)
2. **IETF RFC 7636:** [Proof Key for Code Exchange by OAuth Public Clients (PKCE)](https://datatracker.ietf.org/doc/html/rfc7636)
3. **OWASP Foundation:** [Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) and [REST Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)
4. **Microsoft Azure Well-Architected Framework:** [Scalability and Performance Best Practices](https://learn.microsoft.com/en-us/azure/architecture/framework/scalability/capacity)
5. **NIST Special Publication 800-63B:** [Digital Identity Guidelines: Authentication and Lifecycle Management](https://pages.nist.gov/800-63-3/sp800-63b.html)
