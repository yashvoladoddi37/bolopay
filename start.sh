#!/bin/bash
# BoloPay — start/stop server

PORT=8000
PIDFILE=".server.pid"

case "${1:-start}" in
  start)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
      echo "Server already running (PID $(cat $PIDFILE))"
      echo "  http://localhost:$PORT"
      exit 0
    fi
    source venv/bin/activate
    nohup uvicorn app:app --reload --port $PORT > server.log 2>&1 &
    echo $! > "$PIDFILE"
    echo "Server started (PID $!)"
    echo "  http://localhost:$PORT"
    echo "  Logs: tail -f server.log"
    ;;
  stop)
    if [ -f "$PIDFILE" ]; then
      PID=$(cat $PIDFILE)
      kill "$PID" 2>/dev/null
      # also kill any child uvicorn processes
      pkill -f "uvicorn app:app" 2>/dev/null
      rm -f "$PIDFILE"
      echo "Server stopped"
    else
      pkill -f "uvicorn app:app" 2>/dev/null
      echo "Server stopped"
    fi
    ;;
  restart)
    $0 stop
    sleep 1
    $0 start
    ;;
  *)
    echo "Usage: ./start.sh [start|stop|restart]"
    ;;
esac
