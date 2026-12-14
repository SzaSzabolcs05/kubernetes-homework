# Multi-Component Cloud-Native Application on Kubernetes (UWE3EQ)

## 1. Application Overview
This project implements a containerized, two-tier web application deployed on Kubernetes using Helm.
- **Nginx Frontend:** Serves a static HTML user interface and acts as a reverse proxy forwarding `/api/*` and `/health` requests to the Python backend via Kubernetes internal DNS.
- **Python Backend:** A Flask-based REST API (`/api/message`, `/api/info`, `/api/compute`, `/health`) that performs CPU-intensive prime number calculations.
- **Python Load Generator:** Uses the exact same Docker image as the backend (`APP_MODE=load-generator`) and sends concurrent HTTP requests to the backend Service based on parameters externalized in a ConfigMap.

## 2. Architecture
+-----------------------+
| Browser / HTTP Client |
+-----------+-----------+
            |  External HTTP (NodePort :31888)
            v
+-----------------------+       +-----------------------+
|   Nginx Frontend      |       |   Nginx ConfigMap     |
| (Deployment: 1 pod)   |<------| (nginx.conf, index)   |
+-----------+-----------+       +-----------------------+
            |  Internal HTTP (http://python-backend:5001)
            v
+-----------------------+       +-----------------------+
| Python Backend Service|       |   Python HPA          |
| (ClusterIP :5001)     |       | (min: 2, max: 5, 50%) |
+-----------+-----------+       +-----------+-----------+
            |                               | scales
            v                               v
+-------------------------------------------------------+
| Python Backend Pods (2 to 5 replicas, port 5000)      |
+-------------------------------------------------------+
            ^
            |  Internal HTTP Load (http://python-backend:5001/api/compute)
+-----------+-----------+       +-----------------------+
| Python Load Generator |<------| LoadGen ConfigMap     |
| (Deployment: 1 pod)   |       | (interval, duration)  |
+-----------------------+       +-----------------------+

All components run in the dedicated uwe3eq namespace.

## 3. Docker Image Creation
Both the backend server and the load generator share the same Docker image (szszasza/python-homework), controlled via the APP_MODE environment variable (server or load-generator).
```cd python-app```
```docker build --platform linux/amd64 -t szszasza/python-homework:1.0 .```
```docker push szszasza/python-homework:1.0```

# Version 2.0 for rolling update demonstration
docker build --platform linux/amd64 -t szszasza/python-homework:2.0 .
docker push szszasza/python-homework:2.0

## 4. Kubernetes Deployment
All Kubernetes manifests are templated inside helm/webapp/templates/ and can be rendered as plain YAML manifests using:Bashhelm template webapp ./helm/webapp --namespace uwe3eq
Key resources deployed in namespace uwe3eq:
```python-backend``` Deployment (2 initial replicas, readiness & liveness probes on /health) & ClusterIP Service (port: 5001, targetPort: 5000).
```nginx-frontend``` Deployment (1 replica) & NodePort Service (port: 80, nodePort: 31888), mounting nginx.conf and index.html from nginx-config ConfigMap.
```python-load-generator``` Deployment (1 replica) configured via load-generator-config ConfigMap.

## 5. Load Generation
The load generator runs in APP_MODE=load-generator and reads its parameters via envFrom from load-generator-config:
BACKEND_URL: http://python-backend:5001
REQUEST_INTERVAL: Delay between batches in seconds
COMPUTE_DURATION: Prime calculation duration per request in seconds
CONCURRENT_REQUESTS: Number of parallel worker threads per batch
To apply updated ConfigMap values to running Pods:
```kubectl rollout restart deployment/python-load-generator -n uwe3eq```

## 6. Resource Management
Every Deployment defines CPU and memory requests and limits:
Component            CPU Request  CPU Limit  Memory Request  Memory Limit
python-backend          100m        500m          128Mi           256Mi
nginx-frontend          50m         250m          64Mi            128Mi
python-load-generator   50m         200m          64Mi            128Mi

CPU Requests vs. Limits: Requests reserve guaranteed CPU capacity for scheduling, while limits enforce an upper ceiling.
Exceeding CPU Limit: The container is CPU-throttled by the Linux kernel (slowed down, not killed).
Exceeding Memory Limit: The container is terminated immediately by the OOMKiller (OOMKilled) and restarted by Kubernetes.
Highest CPU Consumer: Under high load, python-backend consumes the most CPU due to prime number calculations.

## 7. Horizontal Pod Autoscaling (HPA)
The python-hpa resource (autoscaling/v2) targets python-backend with minReplicas: 2, maxReplicas: 5, and averageUtilization: 50%.
Relationship between Requests, Utilization, and HPA: HPA calculates CPU utilization percentage relative to the Pod CPU request (100m). When average usage exceeds 50m (50% of 100m), HPA scales up additional replicas up to 5. Once load drops, HPA scales back down to 2 replicas after the stabilization window.

## 8. Fault Tolerance & Recovery
Deployment & ReplicaSet: The Deployment manages declarative updates and owns a ReplicaSet, which continuously ensures the desired number of healthy Pods are running.
Service: Provides a stable ClusterIP/NodePort endpoint and DNS name, routing traffic only to healthy Pods regardless of Pod IP changes.
Pod Deletion Behavior: Deleting a Python or Nginx Pod does not break the application because the ReplicaSet immediately schedules a replacement Pod, and HPA maintains the target replica count.

## 9. Helm Deployment & Operations
The Helm chart (uwe3eqhw) packages all resources and exposes parameters in helm/webapp/values.yaml.Lint & Render:Bashhelm lint ./helm/webapp
```helm template webapp```
```./helm/webapp --namespace uwe3eq```
Install / Upgrade (automated via deploy.sh):
```./deploy.sh```
Inspect Release:
```helm list -n uwe3eq```
```helm status webapp -n uwe3eq```
```helm get values webapp -n uwe3eq```
Uninstall:
```helm uninstall webapp -n uwe3eq```
Uninstalling removes all application resources created by the chart (Deployments, Services, ConfigMaps, HPA), while the uwe3eq namespace itself remains intact because it was created externally.

## 10. Test Results & Verification
# 10.1 Accessing Frontend & Load Balancing Across Backend Pods
$ curl -s [http://10.254.0.88:31888/api/message](http://10.254.0.88:31888/api/message)
{"application":"Kubernetes homework","message":"Hello from Python!"}

$ for i in {1..6}; do curl -s [http://10.254.0.88:31888/api/info](http://10.254.0.88:31888/api/info); 
done
{"hostname":"python-backend-cbc558598-65szq","version":"1.0"}
{"hostname":"python-backend-cbc558598-l65dq","version":"1.0"}
{"hostname":"python-backend-cbc558598-65szq","version":"1.0"}
{"hostname":"python-backend-cbc558598-65szq","version":"1.0"}
{"hostname":"python-backend-cbc558598-l65dq","version":"1.0"}
{"hostname":"python-backend-cbc558598-l65dq","version":"1.0"}

# 10.2 HPA Scale-Up & Resource Monitoring Under High LoadPlaintext$ kubectl get hpa -n uwe3eq -w
NAME         REFERENCE                   TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
python-hpa   Deployment/python-backend   cpu: 209%/50%   2         5         2          13m
python-hpa   Deployment/python-backend   cpu: 401%/50%   2         5         4          14m
python-hpa   Deployment/python-backend   cpu: 499%/50%   2         5         5          14m
python-hpa   Deployment/python-backend   cpu: 474%/50%   2         5         5          14m

$ kubectl top pods -n uwe3eq
NAME                                       CPU(cores)   MEMORY(bytes)
nginx-frontend-64f658d76b-rcmw2            0m           2Mi
python-backend-cbc558598-7hxx4             442m         26Mi
python-backend-cbc558598-9b6mg             440m         26Mi
python-backend-cbc558598-hfm4s             442m         26Mi
python-backend-cbc558598-n7qll             441m         26Mi
python-backend-cbc558598-vnx6b             451m         26Mi
python-load-generator-c5c76fcf5-7lkpp      4m           27Mi

# 10.3 Fault Tolerance (Pod Deletion & Automatic Recovery)
$ kubectl delete pod python-backend-cbc558598-86m79 -n uwe3eq
pod "python-backend-cbc558598-86m79" deleted
$ kubectl delete pod nginx-frontend-64f658d76b-24rtp -n uwe3eq
pod "nginx-frontend-64f658d76b-24rtp" deleted

$ kubectl get pods -n uwe3eq
NAME                                       READY   STATUS    RESTARTS   AGE
nginx-frontend-64f658d76b-fmkrg            1/1     Running   0          18s
python-backend-cbc558598-d2nhq             1/1     Running   0          15m
python-backend-cbc558598-ddk5l             1/1     Running   0          15m
python-backend-cbc558598-snwm4             1/1     Running   0          111s
python-backend-cbc558598-t4nhj             1/1     Running   0          2m8s
python-backend-cbc558598-zkjjg             1/1     Running   0          47s
python-load-generator-75ff8b4b56-z76ct     1/1     Running   0          2m15s

# 10.4 Rolling Update to Version 2.0 & Scale-Down
$ kubectl rollout status deployment/python-backend -n uwe3eq
deployment "python-backend" successfully rolled out

$ curl -s [http://10.254.0.88:31888/api/message](http://10.254.0.88:31888/api/message)
{"application":"Kubernetes homework","message":"Hello from Python v2.0!"}

$ curl -s [http://10.254.0.88:31888/api/info](http://10.254.0.88:31888/api/info)
{"hostname":"python-backend-8484fd777d-gvkbp","version":"2.0"}
