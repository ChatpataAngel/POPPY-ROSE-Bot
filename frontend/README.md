<div align="center">
  <h1>🌹 POPPY ROSE · Cluster Dashboard</h1>
  <p><strong>One browser dashboard for your configured bot instances.</strong></p>
</div>

---

## ✨ Overview

The `frontend/` directory contains a dependency-free static dashboard for POPPY ROSE. It monitors and controls up to four configured Render services from one page and can be deployed to **Vercel without a build step**.

## 📊 What the dashboard shows

- One card per configured Render service, with leader / follower / offline status, bot username, instance ID, uptime, API latency, leader-since time, lease countdown, error count and last error.
- A cluster summary showing the current leader, online count, total errors and shared user / group statistics (when API authentication is configured).
- A **Force re-sync** action on the leader. It calls `POST /api/leadership/release` so a standby instance can take over Telegram polling after the lease is released.
- Automatic refresh choices: **5 seconds**, **10 seconds**, **30 seconds**, **1 minute** or **off**.

When a refresh runs, the dashboard also contacts the configured services. Keeping it open can help wake sleeping Render free services, but it does not guarantee that a hosting provider will keep a service continuously awake.

## 🔌 Connect your Render services

1. Open the dashboard and select **⚙ Manage**.
2. Add a row for each service: enter a label and its public service URL (for example, `https://poppy-1.onrender.com`).
3. Add the shared `DASHBOARD_API_KEY` configured in the Render services.
4. Select **Save**.

Without the API key, the dashboard can still monitor public status information, but statistics and the planned re-sync control remain unavailable because the protected API endpoints return an authorization error.

### 🔐 Browser storage and API key safety

Dashboard settings, including the API key, are stored in the browser's `localStorage`. Use the dashboard only in a trusted browser profile on a device you control. Do not save the key on a shared or public computer, and remove the saved dashboard configuration from the browser when you no longer trust that device.

## 🚀 Deploy to Vercel

### Option A — Vercel CLI

Run from the repository root:

```bash
npx vercel
```

When prompted, select the `frontend` directory as the project root.

### Option B — Vercel dashboard

1. Create a new Vercel project and import the POPPY-ROSE-Bot repository.
2. Set **Root Directory** to `frontend`.
3. Select the **Other** framework preset if Vercel asks for one.
4. Leave the build command and output directory empty; `index.html` is served directly.
5. Deploy.

No Vercel environment variables are required by the static frontend. It communicates with the Render service URLs entered in the dashboard.

## 🔗 API routes used

| Route | Purpose |
| --- | --- |
| `GET /api/status` | Read instance role, uptime, errors and lease information |
| `GET /api/stats` | Read shared user and group counts; requires `X-API-Key` |
| `POST /api/leadership/release` | Ask the current leader to release its lease; requires `X-API-Key` |

The API is implemented in the main repository under `src/api.py`.

## 📁 Frontend files

| File | Responsibility |
| --- | --- |
| `index.html` | Page structure and dashboard card template |
| `styles.css` | Responsive layout and dark rose theme |
| `app.js` | Browser configuration, API polling, service cards and failover action |

---

<sub>POPPY ROSE · Frontend dashboard</sub>
