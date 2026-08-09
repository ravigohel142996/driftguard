import re

def patch_html():
    path = r'e:\driftguard\services\web\public\index.html'
    with open(path, 'r', encoding='utf-8') as f:
        html = f.read()

    # 1. Add Metrics Bar right below header
    metrics_html = """
    <!-- METRICS DASHBOARD -->
    <div style="display: flex; gap: 20px; padding: 20px 24px; background: var(--bg-card); border-bottom: 1px solid var(--border-color);">
        <div style="flex: 1; padding: 15px; background: var(--bg-main); border-radius: var(--radius-md); border: 1px solid var(--border-highlight); text-align: center;">
            <div style="font-size: 12px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 1px; margin-bottom: 5px;">Total Incidents</div>
            <div id="metric-total" style="font-size: 24px; font-weight: bold; color: var(--text-primary);">-</div>
        </div>
        <div style="flex: 1; padding: 15px; background: var(--bg-main); border-radius: var(--radius-md); border: 1px solid var(--border-highlight); text-align: center;">
            <div style="font-size: 12px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 1px; margin-bottom: 5px;">MTTR (Seconds)</div>
            <div id="metric-mttr" style="font-size: 24px; font-weight: bold; color: var(--accent-cyan);">-</div>
        </div>
        <div style="flex: 1; padding: 15px; background: var(--bg-main); border-radius: var(--radius-md); border: 1px solid var(--border-highlight); text-align: center;">
            <div style="font-size: 12px; color: var(--text-secondary); text-transform: uppercase; letter-spacing: 1px; margin-bottom: 5px;">AI Success Rate</div>
            <div id="metric-ai" style="font-size: 24px; font-weight: bold; color: var(--accent-emerald);">-</div>
        </div>
    </div>
"""
    if 'METRICS DASHBOARD' not in html:
        html = html.replace('<div class="layout">', f'{metrics_html}\n  <div class="layout">')

    # 2. Add Settings Button to top right
    settings_btn = """
        <button class="btn btn-secondary" onclick="openSettings()">⚙️ Settings</button>
        <button class="btn btn-secondary" id="refreshBtn" onclick="refreshAll()">🔄 Refresh</button>
"""
    html = html.replace('<button class="btn btn-secondary" id="refreshBtn" onclick="fetchIncidents()">🔄 Refresh</button>', settings_btn)

    # 3. Add Settings Modal HTML before </body>
    settings_modal = """
  <!-- SETTINGS MODAL -->
  <div id="settingsModal" class="modal" style="display:none; position:fixed; top:0; left:0; width:100%; height:100%; background:rgba(0,0,0,0.8); z-index:9999; justify-content:center; align-items:center;">
    <div style="background:var(--bg-card); padding:30px; border-radius:var(--radius-lg); width:400px; border:1px solid var(--border-highlight);">
      <h2 style="margin-bottom:20px;">⚙️ Global Settings</h2>
      
      <div style="margin-bottom:20px;">
        <label style="display:flex; align-items:center; gap:10px; cursor:pointer;">
          <input type="checkbox" id="autoApproveToggle" style="width:18px; height:18px;">
          <strong>Auto-Pilot Mode (Auto-Approve Fixes)</strong>
        </label>
        <div style="font-size:12px; color:var(--text-secondary); margin-top:5px; margin-left:28px;">
          If enabled, DriftGuard AI will automatically apply proposed fixes without waiting for human approval.
        </div>
      </div>

      <div style="margin-bottom:20px;">
        <label style="display:block; margin-bottom:5px; font-weight:bold;">Webhook URL (Slack/Discord)</label>
        <input type="text" id="webhookUrlInput" placeholder="https://hooks.slack.com/..." style="width:100%; padding:10px; border-radius:var(--radius-sm); border:1px solid var(--border-color); background:var(--bg-main); color:white;">
      </div>

      <div style="margin-bottom:30px;">
        <label style="display:block; margin-bottom:5px; font-weight:bold;">LLM API Key (Gemini/Groq)</label>
        <input type="password" id="llmApiKeyInput" placeholder="sk-..." style="width:100%; padding:10px; border-radius:var(--radius-sm); border:1px solid var(--border-color); background:var(--bg-main); color:white;">
      </div>

      <div style="display:flex; justify-content:flex-end; gap:10px;">
        <button class="btn btn-secondary" onclick="closeSettings()">Cancel</button>
        <button class="btn btn-primary" onclick="saveSettings()">Save Changes</button>
      </div>
    </div>
  </div>
"""
    if 'SETTINGS MODAL' not in html:
        html = html.replace('</body>', f'{settings_modal}\n</body>')

    # 4. Add Chaos Control panel to sidebar
    chaos_html = """
      <div class="sidebar-header" style="margin-top:20px;">CHAOS CONTROL</div>
      <div style="padding: 10px;">
        <button class="btn btn-secondary" style="width:100%; margin-bottom:10px; border-color:var(--accent-rose); color:var(--accent-rose);" onclick="triggerChaos('env-break')">💥 Env Break (500)</button>
        <button class="btn btn-secondary" style="width:100%; margin-bottom:10px; border-color:var(--accent-amber); color:var(--accent-amber);" onclick="triggerChaos('crash-loop')">🔄 Crash Loop (500)</button>
        <button class="btn btn-secondary" style="width:100%; margin-bottom:10px; border-color:var(--accent-purple); color:var(--accent-purple);" onclick="triggerChaos('latency-spike')">🐢 Latency Spike (504)</button>
        <button class="btn btn-secondary" style="width:100%; margin-bottom:10px; border-color:var(--accent-cyan); color:var(--accent-cyan);" onclick="triggerChaos('memory-leak')">💧 Memory Leak (503)</button>
      </div>
"""
    if 'CHAOS CONTROL' not in html:
        html = html.replace('</div>\n    <!-- Main Content Area -->', f'{chaos_html}\n    </div>\n    <!-- Main Content Area -->')

    # 5. Add JS functions
    js_funcs = """
    // --- NEW FEATURES JS ---
    async function fetchMetrics() {
      try {
        const res = await fetch(`${API_URL}/metrics`);
        if(res.ok) {
          const data = await res.json();
          document.getElementById('metric-total').innerText = data.total_incidents;
          document.getElementById('metric-mttr').innerText = data.mttr_seconds + 's';
          document.getElementById('metric-ai').innerText = data.ai_success_rate + '%';
        }
      } catch(e) { console.error("Metrics error", e); }
    }

    async function fetchSettings() {
      try {
        const res = await fetch(`${API_URL}/settings`);
        if(res.ok) {
          const data = await res.json();
          document.getElementById('autoApproveToggle').checked = (data.auto_approve === "true");
          document.getElementById('webhookUrlInput').value = data.webhook_url || "";
          document.getElementById('llmApiKeyInput').value = data.LLM_API_KEY || "";
        }
      } catch(e) { console.error("Settings error", e); }
    }

    function openSettings() {
      fetchSettings();
      document.getElementById('settingsModal').style.display = 'flex';
    }

    function closeSettings() {
      document.getElementById('settingsModal').style.display = 'none';
    }

    async function saveSetting(key, value) {
      await fetch(`${API_URL}/settings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key, value })
      });
    }

    async function saveSettings() {
      const autoApprove = document.getElementById('autoApproveToggle').checked ? "true" : "false";
      const webhookUrl = document.getElementById('webhookUrlInput').value;
      const apiKey = document.getElementById('llmApiKeyInput').value;

      await saveSetting("auto_approve", autoApprove);
      await saveSetting("webhook_url", webhookUrl);
      await saveSetting("LLM_API_KEY", apiKey);

      closeSettings();
      alert("Settings saved successfully!");
    }

    async function triggerChaos(scenario) {
      try {
        const res = await fetch(`${API_URL}/chaos/trigger/${scenario}`, { method: 'POST' });
        if(res.ok) {
          alert(`Chaos scenario '${scenario}' injected! Waiting for worker to detect it...`);
        } else {
          alert(`Failed to trigger chaos: ${res.statusText}`);
        }
      } catch(e) {
        alert("Error triggering chaos: " + e.message);
      }
    }

    function refreshAll() {
      fetchIncidents();
      fetchMetrics();
    }
    
    // Auto-refresh metrics every 10 seconds
    setInterval(fetchMetrics, 10000);
    fetchMetrics();
"""
    if 'NEW FEATURES JS' not in html:
        html = html.replace('fetchIncidents();\n  </script>', f'fetchIncidents();\n{js_funcs}\n  </script>')

    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    print("Patched index.html")

if __name__ == '__main__':
    patch_html()
