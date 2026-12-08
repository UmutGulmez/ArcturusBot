"""Start the bot:  python bot.py [--setup | --reset-token | --self-test]

Also the entry point of the packaged app (packaging/ArcturusBot.spec). The code lives in arcturus/.
"""

from arcturus.app import main

if __name__ == "__main__":
    main()
