"""The name of a chat, which agent_chats.py imports. The glance of the Home Screen, the Live Activity and the widget
pushes of the Swift app were here until 2026-12-04 (git history). Move these lines to agent_chats.py and delete this
file."""

# The text of a message of attachments only (AttachmentOnly in the app).
ATTACHMENT_ONLY = '[attachment]'


def chat_label(bot: dict) -> str:
    """The title of a further chat, as Bot.chatLabel: its first message, "Photo" for files alone, or "New agent"."""
    title = (bot.get('chat_title') or '').strip()
    return 'Photo' if title == ATTACHMENT_ONLY else title or 'New agent'
