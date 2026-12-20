"""Who the bot listens to: one person, in their own private chat."""

from telegram.ext import filters

from signalbot.config import TelegramSettings


def owner_only(settings: TelegramSettings) -> filters.BaseFilter:
    """Matches only new messages. Everything else is ignored without a reply.

    The user, chat and chat type must all match. Edited messages don't count,
    so editing an old command can't run it again.
    """
    return (
        filters.UpdateType.MESSAGE
        & filters.ChatType.PRIVATE
        & filters.User(user_id=settings.admin_user_id)
        & filters.Chat(chat_id=settings.chat_id)
    )
