/**
 * Meme Coin Scanner — Deployer Intelligence Worker
 *
 * Free, keyless Solana MVP. Other networks deliberately return "unavailable"
 * until a reliable, free history source is configured and verified.
 *
 * Deploy as a Cloudflare Worker. Do not put private keys or paid API keys here.
 */

const SOLANA_RPC = "https://api.mainnet-beta.solana.com";
const ALLOWED_CHAINS = new Set([
  "solana", "ethereum", "bsc", "base", "arbitrum",
  "polygon", "optimism", "avalanche", "robinhood"
]);

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
  "Content-Type": "application/json; charset=utf-8"
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: corsHeaders });
}

async function rpc(method, params) {
  const response = await fetch(SOLANA_RPC, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params })
  });
  if (!response.ok) throw new Error("Solana RPC returned HTTP " + response.status);
  const payload = await response.json();
  if (payload.error) throw new Error(payload.error.message || "Solana RPC error");
  return payload.result;
}

function pubkey(value) {
  if (typeof value === "string") return value;
  return value && (value.pubkey || value.toString && value.toString()) || "";
}

function isMintInitialization(instruction) {
  const parsed = instruction && instruction.parsed;
  if (!parsed || typeof parsed !== "object") return false;
  const type = String(parsed.type || "").toLowerCase();
  return type === "initializemint" || type === "initializemint2";
}

async function getOldestMintTransaction(mint) {
  let before;
  let oldest = null;
  let pages = 0;

  // Search backwards in bounded pages. If the cap is reached, we cannot
  // claim that the first-ever transaction was found.
  while (pages < 5) {
    const options = { limit: 1000 };
    if (before) options.before = before;
    const signatures = await rpc("getSignaturesForAddress", [mint, options]);
    if (!Array.isArray(signatures) || signatures.length === 0) break;
    oldest = signatures[signatures.length - 1];
    pages += 1;
    if (signatures.length < 1000) {
      return { signature: oldest.signature, complete: true };
    }
    before = oldest.signature;
  }
  return oldest ? { signature: oldest.signature, complete: false } : null;
}

async function getTransaction(signature) {
  return rpc("getTransaction", [
    signature,
    { encoding: "jsonParsed", maxSupportedTransactionVersion: 0 }
  ]);
}

async function analyzeSolana(mint) {
  const oldest = await getOldestMintTransaction(mint);
  if (!oldest) {
    return {
      chain: "solana",
      status: "unknown",
      reason: "No transaction history was returned for this token address.",
      deployer: null
    };
  }

  const creationTx = await getTransaction(oldest.signature);
  const message = creationTx && creationTx.transaction && creationTx.transaction.message;
  const keys = message && message.accountKeys || [];
  const deployer = keys.length ? pubkey(keys[0]) : "";

  if (!deployer) {
    return {
      chain: "solana",
      status: "unknown",
      reason: "The earliest available transaction did not expose a fee payer.",
      deployer: null
    };
  }

  const signatureRows = await rpc("getSignaturesForAddress", [deployer, { limit: 500 }]);
  const sampled = Array.isArray(signatureRows) ? signatureRows : [];
  const txs = [];
  const batch = sampled.slice(0, 100);

  // Keep concurrency low to reduce pressure on the public RPC endpoint.
  for (let i = 0; i < batch.length; i += 5) {
    const group = await Promise.all(batch.slice(i, i + 5).map(async row => {
      try { return await getTransaction(row.signature); }
      catch (_) { return null; }
    }));
    txs.push(...group);
  }

  let observedMintInitializations = 0;
  for (const tx of txs) {
    const instructions = [
      ...((tx && tx.transaction && tx.transaction.message && tx.transaction.message.instructions) || []),
      ...((tx && tx.meta && tx.meta.innerInstructions) || []).flatMap(x => x.instructions || [])
    ];
    if (instructions.some(isMintInitialization)) observedMintInitializations += 1;
  }

  // The current token may be included in the deployer's recent activity.
  const previousObserved = Math.max(0, observedMintInitializations - 1);
  const scanComplete = sampled.length < 500 && sampled.length <= 100;

  let finding = "Repeated launcher activity observed";
  if (previousObserved === 0) finding = "No earlier mint initializations found in the sampled history";
  if (previousObserved >= 4) finding = "Multiple earlier mint initializations observed";

  return {
    chain: "solana",
    status: "partial",
    deployer,
    deployerSource: "Fee payer of the earliest available transaction for the token address; verify launchpad attribution manually.",
    firstTransaction: oldest.signature,
    earliestTransactionSearchComplete: oldest.complete,
    previousLaunchesObserved: previousObserved,
    historyMethod: "Parsed mint-initialization instructions in up to 100 recent deployer transactions.",
    transactionsSampled: txs.filter(Boolean).length,
    historySampleComplete: scanComplete,
    finding,
    warning: "This is an activity signal, not a rug-pull verdict. A launchpad may use separate wallets or factory accounts. Public RPC history is rate-limited; missing activity does not prove a wallet is new."
  };
}

export default {
  async fetch(request) {
    if (request.method === "OPTIONS") return new Response(null, { headers: corsHeaders });

    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return json({
        ok: true,
        service: "Meme Coin Scanner Deployer Intelligence",
        version: "0.1.0",
        implemented: ["solana"],
        notYetAvailable: ["ethereum", "bsc", "base", "arbitrum", "polygon", "optimism", "avalanche", "robinhood"]
      });
    }

    if (request.method !== "POST" || url.pathname !== "/analyze") {
      return json({ error: "Use GET /health or POST /analyze." }, 404);
    }

    let body;
    try { body = await request.json(); }
    catch (_) { return json({ error: "Request body must be valid JSON." }, 400); }

    const chain = String(body.chain || "").toLowerCase();
    const address = String(body.address || "").trim();

    if (!ALLOWED_CHAINS.has(chain)) {
      return json({ error: "Unsupported chain identifier." }, 400);
    }
    if (!address || address.length > 128) {
      return json({ error: "A valid token address is required." }, 400);
    }

    if (chain !== "solana") {
      return json({
        chain,
        status: "unavailable",
        deployer: null,
        reason: "A reliable free transaction-history source has not yet been verified for this network. No result is being guessed."
      });
    }

    try {
      return json(await analyzeSolana(address));
    } catch (error) {
      return json({
        chain,
        status: "unavailable",
        deployer: null,
        reason: error && error.message ? error.message : "Blockchain history could not be retrieved.",
        warning: "The public Solana RPC may be rate-limited. Try again later."
      }, 503);
    }
  }
};
