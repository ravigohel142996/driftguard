/**
 * DriftGuard Web — minimal placeholder.
 * Zero npm dependencies on purpose: fewer things that can break the first
 * deploy. Serves a static placeholder page and its own /health, plus
 * /health/status which will later proxy the real api's /health.
 */
const http = require("http");
const fs = require("fs");
const path = require("path");

const PORT = process.env.PORT || 3000;
const API_URL = process.env.API_URL || ""; // set this once api is live

const server = http.createServer((req, res) => {
  if (req.url === "/health") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "ok" }));
    return;
  }

  if (req.url === "/health/status") {
    // Placeholder response until API_URL is wired up for a real proxy call.
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(
      JSON.stringify({
        status: "ok",
        web: "ok",
        api_url_configured: Boolean(API_URL),
        note: API_URL
          ? "API_URL is set — wire up the real fetch next."
          : "API_URL not set yet — this is a placeholder response.",
      })
    );
    return;
  }

  // Static placeholder page
  const filePath = path.join(__dirname, "public", "index.html");
  fs.readFile(filePath, (err, data) => {
    if (err) {
      res.writeHead(500, { "Content-Type": "text/plain" });
      res.end("index.html not found");
      return;
    }
    res.writeHead(200, { "Content-Type": "text/html" });
    res.end(data);
  });
});

server.listen(PORT, () => {
  console.log(`DriftGuard web placeholder listening on port ${PORT}`);
});
