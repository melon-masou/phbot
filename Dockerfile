FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

ENV DEBUG=false
ENV USER_STATE_LIMIT=10
ENV WINDOW_MINUTES=2
ENV BOTPY_LOG_LEVEL=INFO
ENV PHBOT_CONFIG_PATH=/data/config.json
ENV QQ_BOT_APPID=
ENV QQ_BOT_SECRET=

COPY default_config.json bot.py ./

CMD ["python", "/app/bot.py"]
