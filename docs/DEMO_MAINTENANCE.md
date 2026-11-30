# Production demo maintenance

The shared demo is read-only for visitors. A configured owner account can edit the shared games and watchlist through the [demo maintenance sign-in](https://stock-game-gray.vercel.app/login?mode=demo-maintenance).

Get the project owner's approval before deploying any production demo access change, including provisioning, revocation, and transfer.

## Provision the owner account

1. Register a dedicated account through the production app. Save its username and a unique password in the owner's password manager.
2. Take the account's `user_id` and exact `username` from its successful registration or ordinary sign-in response. Keep the access token private.
3. Set `DEMO_OWNER_USER_ID` and `DEMO_OWNER_USERNAME` together on the production Render backend. Preserve the existing environment variables and deploy the updated configuration. Keep the password in the password manager.
4. Sign in through the maintenance link with the dedicated account. A successful maintenance sign-in opens the shared demo and displays the **Demo maintenance** label. The maintenance session lasts 30 minutes.

## Verify access without changing the demo

Get one bearer token through maintenance sign-in and a separate one through public demo sign-in. Use each token with `GET /game/sessions?include_all=true` on the Render API. Both requests should return HTTP 200 and the same expected shared games.

Send `POST /watchlist/add` with no ticker and the maintenance token. Expect HTTP 422. Repeat with the public demo token and expect HTTP 403 with `Demo account is read-only`. Neither request changes the watchlist.

To revoke maintenance access, remove both owner settings from Render and deploy the updated configuration. Existing maintenance sessions lose write access when the new configuration takes effect. Configure the replacement account's username and ID together when transferring access.
