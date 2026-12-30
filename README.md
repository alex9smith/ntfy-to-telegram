# ntfy-to-telegram

A small, self-hosted service with an [ntfy](https://ntfy.sh)-compatible publish API that forwards messages to Telegram.

Anything that can send a notification to ntfy can send it to Telegram instead, by changing only its URL.

```sh
curl -H "Title: Backup failed" -H "Tags: warning" -H "Priority: high" \
  -d "The disk is full" http://localhost:8080/alerts
```

It keeps no state: a request succeeds once Telegram has accepted the message, and otherwise returns an error.

## Running it

1. Create a bot with [@BotFather](https://t.me/BotFather), which gives you its token.
2. Send your bot a message, then open `https://api.telegram.org/bot<token>/getUpdates` and find `chat.id` in the response. For a group, add the bot to it first.
3. Start the service. This `compose.yaml` runs it with as few permissions as possible:

   ```yaml
   services:
     ntfy-to-telegram:
       image: ghcr.io/alex9smith/ntfy-to-telegram:latest
       restart: unless-stopped
       read_only: true
       cap_drop: [ALL]
       security_opt: ["no-new-privileges:true"]
       ports: ["8080:8080"]
       environment:
         TELEGRAM_BOT_TOKEN: ${TELEGRAM_BOT_TOKEN:?}
         TELEGRAM_CHAT_ID: ${TELEGRAM_CHAT_ID:?}
         AUTH_TOKEN: ${AUTH_TOKEN:?}
   ```

The service speaks plain HTTP. Put it behind a reverse proxy that adds TLS if it's reachable from outside a network you trust.

## Configuration

All settings are environment variables.

| Variable             | Required | Description                                                                           |
| -------------------- | -------- | ------------------------------------------------------------------------------------- |
| `TELEGRAM_BOT_TOKEN` | Yes      | The bot's token. Secret                                                               |
| `TELEGRAM_CHAT_ID`   | Yes      | The chat to send to: a number, or the `@name` of a public channel or group            |
| `AUTH_TOKEN`         | No       | A token that publishers must send. Secret                                             |
| `ALLOWED_TOPICS`     | No       | The topics that can be published to, separated by commas. Secret, if it's used as one |
| `TELEGRAM_API_URL`   | No       | The Bot API server. Default: `https://api.telegram.org`                               |
| `PORT`               | No       | The port to listen on. Default: `8080`                                                |
| `LOG_LEVEL`          | No       | `DEBUG`, `INFO`, `WARNING` or `ERROR`. Default: `INFO`                                |

### Access

Without `AUTH_TOKEN` or `ALLOWED_TOPICS`, anyone who can reach the service can send you messages. Use a long random value for either, such as the output of `openssl rand -hex 24`.

- **`AUTH_TOKEN`** works in each of the ways that ntfy clients send an access token: `Authorization: Bearer <token>`, basic auth with the token as the password and any username, or the [`auth` query parameter](https://docs.ntfy.sh/publish/#query-param).
- **`ALLOWED_TOPICS`** is for publishers that can only be given a URL. As on ntfy.sh, a topic that is hard to guess works as a password.

If both are set, a publisher needs both. Neither they nor the topics in requests are written to the logs.

## API

[`openapi.json`](openapi.json) is the full specification, which the service also serves at `/openapi.json`. [ntfy's documentation](https://docs.ntfy.sh/publish/) describes the features.

| Request                                          | Purpose                                                        |
| ------------------------------------------------ | -------------------------------------------------------------- |
| `POST` or `PUT` `/{topic}`                       | Publish the body as a message, with options in headers or the query |
| `POST` or `PUT` `/`                              | Publish a message as JSON                                      |
| `GET` `/{topic}/publish`, `/send` or `/trigger`  | Publish from a webhook that can only send `GET`                |
| `GET` `/v1/health`                               | Check that the service is up                                   |

### What arrives in Telegram

| ntfy feature                 | In Telegram                                                                       |
| ---------------------------- | --------------------------------------------------------------------------------- |
| Title, message, Markdown     | Formatted text. Anything over Telegram's limit of 4,096 characters is cut off     |
| Tags                         | Emojis for ntfy's short codes, and a list of the rest                             |
| Priority                     | 1 and 2 arrive silently, and 4 and 5 are marked with ❗ and ‼️                    |
| Click, `view` actions        | Buttons, or written out if Telegram doesn't accept the URL, such as `http://nas/` |
| `copy` actions               | Buttons that copy the value                                                       |
| Attachment by URL            | A link with a preview                                                             |

The topic isn't shown, and all topics go to the same chat.

`http` and `broadcast` actions and icons are accepted but have no effect, because Telegram has nothing like them. An update to an earlier message arrives as a new message.

Scheduled delivery, email, phone calls, templates and uploaded files aren't supported. Requests that use them fail with an error rather than sending something else. There is no API to subscribe to topics.

### Failures

Connection errors, server errors and rate limits from Telegram are retried up to 5 times within 25 seconds, with exponential backoff. If the message still can't be delivered, the response is `502`, or `429` with a `Retry-After` header if Telegram's rate limit is the reason. In rare cases, a retry can deliver a message twice.

Give publishers a timeout of at least 30 seconds if you can, so that they see the result.

## Development

You need [uv](https://docs.astral.sh/uv/) 0.14 or later.

```sh
uv sync
uv run ruff check                       # Lint, including that everything has type annotations
uv run ruff format
uv run ty check                         # Check the types
uv run pytest                           # Test. Fails below 95% coverage
uv run python -m scripts.export_openapi # Update openapi.json after changing the API
```

To check the Docker image, build it and run it against a fake Telegram:

```sh
docker build --tag ntfy-to-telegram .
uv run python -m scripts.check_image ntfy-to-telegram
```

Images are published to the GitHub Container Registry:

- Each push to `main` that passes CI publishes an amd64 image, tagged `latest` and with the commit, such as `sha-1a2b3c4`.
- Pushing a tag such as `v0.1.0` publishes that version, for amd64 and arm64.

### Updates

Dependabot checks for updates every week. Minor and patch updates to the Python packages and Docker base images merge themselves once CI passes, and publish a new image. Major updates, and all updates to GitHub Actions, wait to be merged by hand.

## Licence

[MIT](LICENCE). The emoji short codes come from [gemoji](THIRD_PARTY_NOTICES.md).
