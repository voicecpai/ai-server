import OS
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

class SlackClient:
    def __init__(self):
        token = os.getenv("SLACK_BOT_TOKEN")
        if not token: # token이 없다면? 
            raise RuntimeError("SLACK_BOT_TOKEN is not set")

        self.client = WebClient(token=token)

    def send_message(self, channel: str, text: str):
        try:
            response = self.client.chat_postMessage(
                channel=channel,
                text=text
            )
            return response
        except SlackApiError as e:
            raise RuntimeError(f"Slack API error: {e.response['error']}")