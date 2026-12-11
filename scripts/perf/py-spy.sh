CONTAINER_NAME_FILTER="fastapi" 
CONTAINER_ID=$(docker compose ps -q api)

if [ -z "$CONTAINER_ID" ]; then
    echo "❌ Контейнер не найден. Проверь фильтр '$CONTAINER_NAME_FILTER' в docker ps."
    exit 1
fi
echo "✅ Контейнер: $CONTAINER_ID"


UVICORN_PID=$(docker exec "$CONTAINER_ID" sh -c "ps -ef | grep 'python' | awk '{print \$2}'" | head -n 1)

if [ -z "$UVICORN_PID" ]; then
    echo "❌ Процесс uvicorn не найден внутри контейнера."
    exit 1
fi
echo "✅ PID python: $UVICORN_PID"

docker run --rm -it \
  --pid=container:"$CONTAINER_ID" \
  --cap-add=SYS_PTRACE \
  --security-opt seccomp=unconfined \
  -v "$(pwd)":/data \
  python:3.13-slim \
  sh -c "pip install py-spy && py-spy record --pid $UVICORN_PID --duration 15 --rate 100 -f speedscope -o /data/pyspy.json"
