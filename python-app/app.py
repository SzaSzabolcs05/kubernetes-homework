import os
import time
import socket
import logging
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, jsonify, request
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
app = Flask(__name__)

APP_VERSION = os.getenv("APP_VERSION", "1.0")

def compute_primes(duration_seconds: float) -> int:
    end_time = time.time() + duration_seconds
    count = 0
    num = 2
    while time.time() < end_time:
        is_prime = True
        for i in range(2, int(num ** 0.5) + 1):
            if num % i == 0:
                is_prime = False
                break
        if is_prime:
            count += 1
        num += 1
    return count

@app.route("/api/message", methods=["GET"])
def get_message():
    return jsonify({
        "message": "Hello from Python!",
        "application": "Kubernetes homework"
    })

@app.route("/api/info", methods=["GET"])
def get_info():
    return jsonify({
        "hostname": socket.gethostname(),
        "version": APP_VERSION
    })

@app.route("/api/compute", methods=["GET"])
def compute():
    try:
        seconds = float(request.args.get("seconds", 2))
    except ValueError:
        seconds = 2.0
    seconds = max(0.1, min(seconds, 15.0))
    start_time = time.time()
    result = compute_primes(seconds)
    elapsed = round(time.time() - start_time, 2)
    return jsonify({
        "hostname": socket.gethostname(),
        "execution_time": elapsed,
        "calculation": "prime numbers",
        "result": result
    })

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "healthy"}), 200

def send_single_request(backend_url: str, compute_duration: int):
    target = f"{backend_url}/api/compute?seconds={compute_duration}"
    try:
        resp = requests.get(target, timeout=compute_duration + 5)
        logging.info(f"Status: {resp.status_code} | Response: {resp.json()}")
    except Exception as e:
        logging.error(f"Request failed to {target}: {e}")

def run_load_generator():
    backend_url = os.getenv("BACKEND_URL", "http://python-backend:5001").rstrip("/")
    request_interval = float(os.getenv("REQUEST_INTERVAL", "1"))
    compute_duration = int(os.getenv("COMPUTE_DURATION", "5"))
    concurrent_requests = int(os.getenv("CONCURRENT_REQUESTS", "3"))

    logging.info(
        f"Starting Load Generator -> URL: {backend_url}, Interval: {request_interval}s, "
        f"Duration: {compute_duration}s, Concurrency: {concurrent_requests}"
    )

    with ThreadPoolExecutor(max_workers=max(1, concurrent_requests)) as executor:
        while True:
            futures = [
                executor.submit(send_single_request, backend_url, compute_duration)
                for _ in range(concurrent_requests)
            ]
            for f in futures:
                f.result()
            time.sleep(request_interval)

if __name__ == "__main__":
    mode = os.getenv("APP_MODE", "server").lower()
    if mode == "load-generator":
        run_load_generator()
    else:
        app.run(host="0.0.0.0", port=5000)
