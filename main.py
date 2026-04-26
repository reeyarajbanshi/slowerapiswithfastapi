import sqlite3
import secrets
from pydantic import BaseModel
from fastapi import FastAPI, Depends, HTTPException, Header, Request, BackgroundTasks
import datetime
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

def main():
    app = FastAPI()

    class Vocabwords(BaseModel):
        word: str
        definition: str

    # database creation
    conn = sqlite3.connect("vocabulary.db")
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS vocabulary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT NOT NULL,
                definition TEXT NOT NULL
        )
    """)
    conn.commit()

    # creating api keys
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT NOT NULL UNIQUE,
                owner TEXT NOT NULL
        )
    """)
    conn.commit()

    def create_api_key(owner: str) -> str:
        key = secrets.token_hex(16)
        cursor.execute(
            "INSERT INTO api_keys (key, owner) VALUES (?, ?)",
            (key, owner)
        )
        conn.commit()
        return key

    # api usage log
    def log_request(route: str, api_key: str):
        with open("requests.log", "a") as f:
            f.write(f"{datetime.datetime.now()} - {route} - {api_key}\n")

    # register for api key
    class RegisterBody(BaseModel):
        name: str

    @app.post("/register")
    async def register(body: RegisterBody):
        key = create_api_key(body.name)
        return {"api_key": key, "message": "Save this key! You won't be able to see it again!"}

    # verifying api keys
    async def verify_api_key(x_api_key: str = Header()):
        cursor.execute("SELECT * FROM api_keys WHERE key = ?", (x_api_key,))
        result = cursor.fetchone()
        if result is None:
            raise HTTPException(status_code = 401, detail = "Invalid API Key")
        return result

    # rate limiting
    def get_api_key(request: Request) -> str:
        return request.headers.get("x-api-key", "unknown")

    limiter = Limiter(key_func = get_api_key)
    app.state.limiter = limiter

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded. Try again later!"}
        )

    # routes 
    @app.post("/vocab", dependencies=[Depends(verify_api_key)])
    @limiter.limit("10/minute")
    async def add_words(term: Vocabwords, background_tasks: BackgroundTasks, request: Request):
        conn = sqlite3.connect("vocabulary.db")
        cursor = conn.cursor()
        cursor.execute("INSERT INTO vocabulary (word, definition) VALUES (?, ?)",
                    (term.word, term.definition)
                    )
        conn.commit()
        background_tasks.add_task(log_request, "/vocab", request.headers.get("x-api-key"))
        return "Added"

    @app.delete("/vocab/{word_id}/delete", dependencies=[Depends(verify_api_key)])
    @limiter.limit("10/minute")
    async def delete_words(word_id: int, background_tasks: BackgroundTasks, request: Request):
        cursor.execute("DELETE FROM vocabulary WHERE id = ?", (word_id,))
        conn.commit()
        background_tasks.add_task(log_request, "/vocab", request.headers.get("x-api-key"))
        return "Deleted"

    @app.get("/vocab")
    @limiter.limit("30/minute")
    async def get_words(background_tasks: BackgroundTasks, request: Request):
        conn = sqlite3.connect("vocabulary.db")
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM vocabulary")
        words = cursor.fetchall()
        conn.close()
        background_tasks.add_task(log_request, "/vocab", request.headers.get("x-api-key"))
        return [{"id": w[0], "word": w[1], "definition": w[2]} for w in words]

if __name__ == "__main__":
    main()