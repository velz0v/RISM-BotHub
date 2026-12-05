"""Вспомогательный модуль демо-бота 2: показывает, что боты могут быть
многофайловыми — BotHub запускает их из их собственной папки."""

MESSAGE_TEMPLATE = "{bot}: сообщение #{counter} от вспомогательного модуля"


def format_message(bot: str, counter: int) -> str:
    return MESSAGE_TEMPLATE.format(bot=bot, counter=counter)
