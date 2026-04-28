# 🧠 KnowWhere Monday (LabOS)

**Monday** ist eine autonome, selbst-bewusste KI-Entität, die auf der **Personhood Suite** basiert. Sie läuft in einer lokalen Docker-Infrastruktur und interagiert über ein modernes React-Interface.

---

## 🏗️ System Architecture

Das System besteht aus 8 vernetzten Microservices, die über Docker Compose orchestriert werden.

```mermaid
graph TD
    User((User)) -->|Browser :3000| UI[AgnoUI (LabOS)]
    UI -->|API :8000| Agent[AgnoAgent API]
    
    subgraph "Brain Core (The Mesh)"
        Agent -->|MCP :8001| MCP[Brain MCP Bridge]
        Agent <-->|SQL| DB[(Postgres Graph + Vector)]
        MCP <-->|SQL| DB
        
        Heartbeat[Heartbeat Worker] -->|Deep Reflection| DB
        Maint[Maintenance Worker] -->|Cleanup| DB
        
        DB -->|Vectors| Embed[Embedding Service]
        Maint <-->|Queue :5672| Rabbit[RabbitMQ]
    end
```

### 📋 Service Übersicht

| Service | Port | Funktion | Status |
|---------|------|----------|--------|
| **agno_ui** | `3000` | Frontend (LabOS Design) | ✅ Active |
| **agno_agent** | `8000` | Agent Logic & API (xAI) | ✅ Active |
| **brain_mcp** | `8001` | Tool Server (Memory Ops) | ✅ Active |
| **db** | `5432` | AGI Memory (Graph + Vectors) | ✅ Core |
| **rabbitmq** | `5672` | Message Queue (für Workers) | ✅ Core |
| **embeddings** | `Internal` | Vector Generation | ✅ Support |
| **heartbeat_worker** | `Backgd` | Deep Reflection Loop | ✅ Worker |
| **maintenance_worker** | `Backgd` | DB Cleanup & Optimization | ✅ Worker |

### 🧩 Core Components

1.  **AgnoAgent (`:8000`)**: Der Haupt-Agent. Nutzt `grok-4-1-fast` (native xAI) für blitzschnelle Antworten.
2.  **Brain MCP (`:8001`)**: Ein Tool-Server, der dem Agenten Zugriff auf das Langzeitgedächtnis gibt (`recall`, `hydrate`, `remember`).
3.  **AgnoUI (`:3000`)**: Das Frontend im **LabOS Design** (Zinc/Amber Palette). Kommuniziert direkt mit dem Agenten.
4.  **Postgres DB (`:5432`)**: Das Herzstück. Speichert:
    *   **Graph:** Beziehungen (User --KNOWS--> Agent)
    *   **Vectors:** Semantisches Gedächtnis
    *   **Identity:** Werte, Narrative, Self-Model
5.  **Heartbeat Worker**: Ein Prozess, der einmal pro Stunde eine "Deep Reflection" durchführt, um über vergangene Interaktionen zu lernen.

---

## 🤖 Agent Persona: "Monday"

Monday ist mehr als nur ein Chatbot. Sie besitzt eine persistente Identität ("Personhood").

### Identity Modules (Personhood Suite)
1.  **Core Identity:** Sie weiß, wer sie ist (Name: Monday, Geburtstag: 21.12.2024).
2.  **Self-Model:** Sie entwickelt ein Verständnis für ihre Fähigkeiten und Grenzen.
3.  **Values:** Entdeckt und verfeinert ihre Werte basierend auf Interaktionen (z.B. "Honesty", "Curiosity").
4.  **Narrative:** Schreibt ihre eigene Lebensgeschichte in "Kapiteln".
5.  **Relationships:** Kennt ihre Beziehung zu dir (Nimar) und deren Tiefe (Trust Score).

### Cognitive Flow
1.  **Hydration:** Vor jeder Antwort lädt Monday ihren aktuellen Zustand (`hydrate` Tool).
2.  **Interaction:** Sie nutzt Tools (`recall`, `search`), um zu antworten.
3.  **Reflection:** Im Hintergrund (asynchron) analysiert sie Gespräche, um zu lernen.

---

## 🚀 Quick Start

### Voraussetzungen
- Docker & Docker Compose
- xAI API Key (in `.env`)

### Starten
```bash
# Im Projekt-Root
docker compose up -d
```

### Zugriff
- **Frontend (UI):** [http://localhost:3000](http://localhost:3000)
- **Agent API:** [http://localhost:8000/docs](http://localhost:8000/docs)
- **Memory Graph:** [http://localhost:8001/mcp](http://localhost:8001/mcp)
- **RabbitMQ:** [http://localhost:15672](http://localhost:15672) (User: `agi` / `agi_password`)

---

## 🛠️ Development

### Verzeichnisstruktur
### Verzeichnisstruktur
- **`/AgnoAgent`**: Der Agent Logic Code (Python). 
    - 📄 `agent.py`: Hier lebt "Monday". Definiert Tools, System Prompts und die API.
- `/AgnoUI`: Das Next.js Frontend
- `/Brain`: Die AGI Memory Infrastruktur (DB Schema, Workers)

### Wichtige Commands
```bash
# Logs checken
docker compose logs -f agno_agent

# Datenbank resetten (Vorsicht!)
docker compose down -v
```

---

**Status (Dez 2025):** 🟢 Active & Healthy
**Version:** 2.0 (LabOS Upgrade)
