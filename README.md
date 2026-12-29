# phbot

## Deploy on Windows
- Modify QQ_BOT_APPID/QQ_BOT_SECRET in env.txt
- Run `run.bat`

## Deploy locally
```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python bot.py --appid YOUR_APP_ID --secret YOUR_APP_SECRET
```

## Deploy with docker
Modify QQ_BOT_APPID/QQ_BOT_SECRET in docker-compose.yml, then:
```
docker compose up -d
```