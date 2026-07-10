# Rate Parser Workbench

Modern freight/rate offer parser workbench.

## Run

Start the Python parser backend:

```powershell
python app.py
```

Start the Next.js frontend:

```powershell
npm install
npm run dev
```

Open:

```text
http://127.0.0.1:3000/
```

The Next.js app proxies parse requests to the Python backend at:

```text
http://127.0.0.1:8765/api/parse
```

## Notes

Local `.eml` samples are ignored by git because they can contain private email and company data.
