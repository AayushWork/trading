#!/usr/bin/env node
import { McpServer } from "@modelcontextprotocol/server";
import { StdioServerTransport } from "@modelcontextprotocol/server/stdio";
import { z } from "zod";
import { spawn } from "child_process";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WORKSPACE_DIR = path.resolve(__dirname, "../..");
const PYTHON_PATH = path.join(WORKSPACE_DIR, ".venv/bin/python");

const server = new McpServer({
  name: "zerodha-trading-mcp",
  version: "1.0.0",
});

function runPythonCommand(code: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const proc = spawn(PYTHON_PATH, ["-c", code], {
      cwd: WORKSPACE_DIR,
      env: { ...process.env, PYTHONPATH: WORKSPACE_DIR },
    });

    let stdout = "";
    let stderr = "";

    proc.stdout.on("data", (data: Buffer) => {
      stdout += data.toString();
    });

    proc.stderr.on("data", (data: Buffer) => {
      stderr += data.toString();
    });

    proc.on("close", (code: number | null) => {
      if (code === 0) {
        resolve(stdout.trim());
      } else {
        reject(new Error(`Python Error (Exit ${code}): ${stderr || stdout}`));
      }
    });
  });
}

// Tool 1: Get Zerodha Login URL
server.registerTool(
  "zerodha_get_login_url",
  {
    description: "Get the official Zerodha Kite login URL for secure morning authentication. Enter your password & OTP on Kite to generate today's session.",
    inputSchema: z.object({}),
  },
  async () => {
    try {
      const code = `
from src.auth.session import KiteAuthManager
from config.config import config
auth = KiteAuthManager(api_key=config.credentials.api_key, api_secret=config.credentials.api_secret)
print(auth.get_login_url())
`;
      const url = await runPythonCommand(code);
      return {
        content: [
          {
            type: "text",
            text: `🔗 **Zerodha Kite Login URL:**\n${url}\n\n1. Open this link in your browser.\n2. Login securely on Zerodha with your password & phone OTP.\n3. Copy the 'request_token' from the redirected URL (or let the local receiver catch it at http://127.0.0.1:5000/callback) and submit it using \`zerodha_submit_request_token\`.`,
          },
        ],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 2: Submit Request Token
server.registerTool(
  "zerodha_submit_request_token",
  {
    description: "Exchange the request_token obtained from Zerodha login redirect URL for the daily access token.",
    inputSchema: z.object({
      request_token: z.string().describe("The request_token from the redirected URL query parameter"),
    }),
  },
  async ({ request_token }) => {
    try {
      const code = `
from src.auth.session import KiteAuthManager
from config.config import config
auth = KiteAuthManager(api_key=config.credentials.api_key, api_secret=config.credentials.api_secret)
token = auth.generate_session_from_request_token("${request_token.trim()}")
print("AUTHENTICATED_OK")
`;
      await runPythonCommand(code);
      return {
        content: [
          {
            type: "text",
            text: `✅ **Successfully Authenticated with Zerodha Kite Connect!** Daily access token has been generated and cached. You are ready to trade for today.`,
          },
        ],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Authentication Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 3: Get Portfolio Status & Account Margins
server.registerTool(
  "zerodha_get_portfolio_status",
  {
    description: "Get real-time portfolio status, available cash, open positions, unrealized PnL, and trailing stop-loss levels.",
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("paper").describe("Execution mode ('paper' or 'live')"),
    }),
  },
  async ({ mode }) => {
    try {
      const code = `
import json
from src.execution.runner import AutonomousTradingAgent
agent = AutonomousTradingAgent(mode="${mode}")
overview = agent.get_account_overview()
positions = [
    {
        "symbol": p.symbol,
        "quantity": p.quantity,
        "entry_price": p.entry_price,
        "current_price": p.current_price,
        "stop_loss": p.stop_loss,
        "unrealized_pnl": p.unrealized_pnl,
        "return_pct": p.return_pct,
    }
    for p in agent.paper_broker.positions.values()
]
print(json.dumps({"account": overview, "positions": positions}, indent=2))
`;
      const result = await runPythonCommand(code);
      return {
        content: [{ type: "text", text: result }],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 4: Scan Watchlist for Breakout Opportunities
server.registerTool(
  "zerodha_scan_market_opportunities",
  {
    description: "Scan Nifty 500 multibaggers and ETFs for Volatility Contraction Pattern (VCP) breakouts and momentum triggers.",
    inputSchema: z.object({}),
  },
  async () => {
    try {
      const code = `
import json
from src.execution.runner import AutonomousTradingAgent
agent = AutonomousTradingAgent()
signals = agent.screener.scan_and_generate_signals()
out = [
    {
        "symbol": s.symbol,
        "signal": s.signal_type.value,
        "entry_price": s.entry_price,
        "stop_loss": s.stop_loss,
        "target_price": s.target_price,
        "reason": s.reason
    }
    for s in signals
]
print(json.dumps(out, indent=2))
`;
      const result = await runPythonCommand(code);
      return {
        content: [{ type: "text", text: result }],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 5: Scan & Execute Breakout Trades
server.registerTool(
  "zerodha_execute_scan_trades",
  {
    description: "Scan the universe for valid signals and automatically execute risk-sized entries within capital limits.",
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("paper").describe("Execution mode: 'paper' (dry run) or 'live' (real Zerodha order)"),
      initial_capital: z.number().default(100000.0).describe("Starting capital in INR (default ₹1,00,000)"),
      max_positions: z.number().default(3).describe("Max open positions (capital split, default 3)"),
    }),
  },
  async ({ mode, initial_capital, max_positions }) => {
    try {
      const code = `
import json
from src.execution.runner import AutonomousTradingAgent
agent = AutonomousTradingAgent(mode="${mode}", initial_capital=${initial_capital}, max_positions=${max_positions})
trades = agent.scan_and_execute()
print(json.dumps(trades, indent=2))
`;
      const result = await runPythonCommand(code);
      return {
        content: [
          {
            type: "text",
            text: `🚀 **Execution Result (${mode.toUpperCase()} Mode):**\n${result}`,
          },
        ],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 6: Update Trailing Stops
server.registerTool(
  "zerodha_update_trailing_stops",
  {
    description: "Update market LTP and dynamically ratchet trailing stop-loss levels for all open positions.",
    inputSchema: z.object({}),
  },
  async () => {
    try {
      const code = `
import json
from src.execution.runner import AutonomousTradingAgent
agent = AutonomousTradingAgent()
updated = agent.update_positions_and_stops()
print(json.dumps(updated, indent=2))
`;
      const result = await runPythonCommand(code);
      return {
        content: [{ type: "text", text: `🔄 **Updated Positions:**\n${result}` }],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 7: Emergency Square-Off
server.registerTool(
  "zerodha_emergency_square_off",
  {
    description: "Emergency circuit breaker: Immediately market exit and close all active positions.",
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("paper").describe("Execution mode: 'paper' or 'live'"),
    }),
  },
  async ({ mode }) => {
    try {
      const code = `
from src.execution.runner import AutonomousTradingAgent
agent = AutonomousTradingAgent(mode="${mode}")
closed = agent.emergency_square_off_all()
print(closed)
`;
      const closed = await runPythonCommand(code);
      return {
        content: [
          {
            type: "text",
            text: `🚨 **Emergency Square-Off Complete:** Successfully liquidated ${closed} active positions in ${mode.toUpperCase()} mode.`,
          },
        ],
      };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
  console.error("zerodha-trading-mcp running on stdio");
}

main().catch((error) => {
  console.error("Fatal error:", error);
  process.exit(1);
});
