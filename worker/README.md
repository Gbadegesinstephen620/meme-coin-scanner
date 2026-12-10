# Deployer Intelligence Worker

This is the backend for the Meme Coin Scanner's Deployer Intelligence feature.

## Current coverage

- **Solana:** experimental, keyless MVP. It looks for the earliest available transaction for the token address, uses that transaction's fee payer as a *candidate* deployer, then samples recent transactions from that wallet for parsed mint-initialization instructions.
- **Ethereum, BSC, Base, Arbitrum, Polygon, Optimism, Avalanche and Robinhood Chain:** explicitly return `unavailable` until a reliable free transaction-history provider and correct launch-wallet attribution are verified.

This is intentionally conservative. A fee payer is not guaranteed to be the true launch creator, especially when a launchpad or relayer uses separate wallets. The result is an activity signal, not a rug-pull verdict.

## Deploy on Cloudflare

1. Sign in to Cloudflare and open **Workers & Pages**.
2. Choose **Create application** → **Create Worker**.
3. Give it a name such as `meme-coin-scanner-deployer`.
4. Open **Edit code**.
5. Replace the starter code with the full contents of `deployer-intelligence.js` from this folder.
6. Choose **Deploy**.
7. Open the deployed Worker URL and add `/health`. It should return JSON with `ok: true` and list Solana as the only implemented network.
8. Keep the Worker URL. It will be connected to the website after the endpoint is deployed and tested.

## API

### Health check

`GET /health`

### Analyze a token

`POST /analyze`

JSON body:

```json
{
  "chain": "solana",
  "address": "TOKEN_MINT_ADDRESS"
}
```

The Worker currently uses Solana's public mainnet RPC. It does not require an API key, but the public endpoint is rate-limited and has no production SLA.

## Important limitations

- The Solana history scan is bounded to avoid overwhelming the public RPC.
- It samples up to 100 recent transactions from the candidate deployer wallet; the observed count is a lower bound, not a complete lifetime count.
- A zero count means no earlier mint initialization was found in the sample. It does **not** prove this is the wallet's first-ever launch.
- The Worker never labels a wallet or token a rug solely because it has launched multiple tokens.
- Do not add paid API keys or private credentials to the public GitHub repository.
