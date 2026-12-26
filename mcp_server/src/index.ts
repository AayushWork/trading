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
  version: "1.1.0",
});

/**
 * Runs Python source in the workspace venv. User-supplied values are passed through
 * argv (sys.argv[1:]) and never interpolated into the source.
 */
function runPythonCommand(code: string, args: string[] = []): Promise<string> {
  return new Promise((resolve, reject) => {
    const proc = spawn(PYTHON_PATH, ["-c", code, ...args], {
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

    proc.on("close", (exitCode: number | null) => {
      if (exitCode === 0) {
        resolve(stdout.trim());
      } else {
        reject(new Error(`Python Error (Exit ${exitCode}): ${stderr || stdout}`));
      }
    });
  });
}

// Shared Python prelude: builds the agent; in live mode it restores the cached Kite session
// and aborts if there is none. Reads mode / capital / max positions from sys.argv.
const AGENT_PRELUDE = `
import sys, json
from src.execution.runner import AutonomousTradingAgent
mode = sys.argv[1] if len(sys.argv) > 1 else "paper"
capital = float(sys.argv[2]) if len(sys.argv) > 2 else 100000.0
max_pos = int(sys.argv[3]) if len(sys.argv) > 3 else 3
agent = AutonomousTradingAgent(mode=mode, initial_capital=capital, max_positions=max_pos)
if mode == "live":
    auth = agent.initialize_auth()
    if not auth.get("authenticated"):
        raise SystemExit("Live mode requires a valid Kite session today: " + json.dumps(auth))
`;

const PAPER_NOTE =
  "Paper mode keeps its state in memory only: every MCP call starts a fresh paper account, so paper positions do not persist between calls.";

// Tool 1: Get Zerodha Login URL
server.registerTool(
  "zerodha_get_login_url",
  {
    description: "Get the official Zerodha Kite login URL for the daily authentication. Enter your password & OTP on Kite to generate today's session.",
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
            text: `🔗 **Zerodha Kite Login URL:**\n${url}\n\n1. Open this link in your browser.\n2. Login on Zerodha with your password & phone OTP.\n3. Copy the 'request_token' from the redirected URL and submit it using \`zerodha_submit_request_token\`.`,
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
    description: "Exchange the request_token obtained from the Zerodha login redirect URL for the daily access token.",
    inputSchema: z.object({
      request_token: z.string().describe("The request_token from the redirected URL query parameter"),
    }),
  },
  async ({ request_token }) => {
    try {
      const code = `
import sys
from src.auth.session import KiteAuthManager
from config.config import config
auth = KiteAuthManager(api_key=config.credentials.api_key, api_secret=config.credentials.api_secret)
auth.generate_session_from_request_token(sys.argv[1])
print("AUTHENTICATED_OK")
`;
      await runPythonCommand(code, [request_token.trim()]);
      return {
        content: [
          {
            type: "text",
            text: `✅ **Authenticated with Zerodha Kite Connect.** Today's access token has been cached.`,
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
    description: `Account overview and open positions. Live mode reads Zerodha holdings + net positions (stop-losses live on Zerodha as GTTs, so stop_loss is null). ${PAPER_NOTE}`,
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("paper").describe("Execution mode ('paper' or 'live')"),
    }),
  },
  async ({ mode }) => {
    try {
      const code = `${AGENT_PRELUDE}
print(json.dumps({"account": agent.get_account_overview(), "positions": agent.get_position_rows()}, indent=2, default=str))
`;
      const result = await runPythonCommand(code, [mode]);
      return { content: [{ type: "text", text: result }] };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 4: Scan Watchlist for Breakout Opportunities
server.registerTool(
  "zerodha_scan_market_opportunities",
  {
    description:
      "Scan the default universe (Nifty momentum/growth names, Nifty 50 blue chips and liquid ETFs; about 40 symbols) with the default VCP breakout strategy using Yahoo Finance daily data. Results are ranked by 63-bar return.",
    inputSchema: z.object({}),
  },
  async () => {
    try {
      const code = `${AGENT_PRELUDE}
signals = agent.screener.scan_and_generate_signals()
out = [
    {
        "symbol": s.symbol,
        "signal": s.signal_type.value,
        "entry_price": s.entry_price,
        "stop_loss": s.stop_loss,
        "target_price": s.target_price,
        "reason": s.reason,
        "rank_score": s.metadata.get("rank_score") if s.metadata else None,
    }
    for s in signals
]
print(json.dumps(out, indent=2, default=str))
`;
      const result = await runPythonCommand(code);
      return { content: [{ type: "text", text: result }] };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 5: Scan & Execute Breakout Trades
server.registerTool(
  "zerodha_execute_scan_trades",
  {
    description: `Scan the universe for BUY signals and place risk-sized entries (live: CNC market buy + GTT stop-loss). ${PAPER_NOTE}`,
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("paper").describe("Execution mode: 'paper' (dry run) or 'live' (real Zerodha orders)"),
      initial_capital: z.number().positive().default(100000.0).describe("Capital in INR used for sizing (default ₹1,00,000)"),
      max_positions: z.number().int().positive().default(3).describe("Max open positions (capital split, default 3)"),
    }),
  },
  async ({ mode, initial_capital, max_positions }) => {
    try {
      const code = `${AGENT_PRELUDE}
print(json.dumps(agent.scan_and_execute(), indent=2, default=str))
`;
      const result = await runPythonCommand(code, [mode, String(initial_capital), String(max_positions)]);
      return {
        content: [{ type: "text", text: `🚀 **Execution Result (${mode.toUpperCase()} Mode):**\n${result}` }],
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
    description:
      "Ratchet trailing stops for open positions (live: modifies Zerodha GTT stop-loss triggers; never lowers a stop). Also refreshes the daily-loss circuit breaker. " +
      PAPER_NOTE,
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("live").describe("Execution mode: 'live' (default) or 'paper'"),
    }),
  },
  async ({ mode }) => {
    try {
      const code = `${AGENT_PRELUDE}
print(json.dumps(agent.update_positions_and_stops(), indent=2, default=str))
`;
      const result = await runPythonCommand(code, [mode]);
      return { content: [{ type: "text", text: `🔄 **Updated Positions (${mode.toUpperCase()}):**\n${result}` }] };
    } catch (err: any) {
      return { content: [{ type: "text", text: `Error: ${err.message}` }], isError: true };
    }
  }
);

// Tool 7: Emergency Square-Off
server.registerTool(
  "zerodha_emergency_square_off",
  {
    description: "Emergency exit: cancel GTT stops and market-sell every open holding/position. Reports how many positions were actually closed.",
    inputSchema: z.object({
      mode: z.enum(["paper", "live"]).default("live").describe("Execution mode: 'live' (default) or 'paper'"),
    }),
  },
  async ({ mode }) => {
    try {
      const code = `${AGENT_PRELUDE}
print(agent.emergency_square_off_all())
`;
      const closed = await runPythonCommand(code, [mode]);
      return {
        content: [
          {
            type: "text",
            text: `🚨 **Emergency Square-Off (${mode.toUpperCase()}):** ${closed} position(s) closed. If this is 0 while you hold positions, check that your Kite session is valid and review the logs.`,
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
