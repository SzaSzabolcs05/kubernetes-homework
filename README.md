# Többkomponensű Cloud-Native Alkalmazás Kubernetes Környezetben

## 1. Az alkalmazás áttekintése

A megoldás szemlélteti a reverse proxy működését, a terhelés alapú horizontális automatikus skálázást (HPA), a ConfigMap-alapú konfigurációkezelést, a podok törlésével szembeni hibatűrést, valamint a leállásmentes verziófrissítést (rolling update).

* **Nginx Frontend (`nginx-frontend`):** Statikus HTML felhasználói felületet szolgál ki, és reverse proxyként továbbítja az `/api/*` valamint a `/health` HTTP kéréseket a belső Python backend Service felé a Kubernetes belső DNS-én keresztül.
* **Python Backend (`python-backend`):** Flask alapú REST API (`/api/message`, `/api/info`, `/api/compute`, `/health` végpontokkal). Az `/api/compute` végpont CPU-intenzív prímszám-keresést végez, amellyel valós processzorterhelés generálható.
* **Python Terhelésgenerátor (`python-load-generator`):** Ugyanabból a Docker image-ből indul, mint a backend, azonban az `APP_MODE=load-generator` környezeti változó hatására terhelésgeneráló módban fut, és párhuzamos HTTP kérésekkel terheli a backend szolgáltatást a ConfigMap-ben megadott paraméterek alapján.

## 2. Rendszerarchitektúra

Minden komponens elkülönítve, az `uwe3eq` névtérben fut. A külső kérések az Nginx NodePort Service-en (`31888`-as port) keresztül lépnek be a klaszterbe, ahonnan az Nginx belső hálózaton továbbítja az API hívásokat a Python backend ClusterIP Service felé (`5001`-es port -> konténer `5000`-es port).

```text
+-----------------------+
| Böngésző / HTTP Kliens|
+-----------+-----------+
            |  Külső HTTP (NodePort :31888)
            v
+-----------------------+       +-----------------------+
|   Nginx Frontend      |       |   Nginx ConfigMap     |
| (Deployment: 1 pod)   |<------| (nginx.conf, index)   |
+-----------+-----------+       +-----------------------+
            |  Belső HTTP (http://python-backend:5001)
            v
+-----------------------+       +-----------------------+
| Python Backend Service|       |   Python HPA          |
| (ClusterIP :5001)     |       | (min: 2, max: 5, 50%) |
+-----------+-----------+       +-----------+-----------+
            |                               | skálázza
            v                               v
+-------------------------------------------------------+
| Python Backend Pods (2–5 replika, 5000-es port)      |
+-------------------------------------------------------+
            ^
            |  Belső HTTP terhelés (http://python-backend:5001/api/compute)
+-----------+-----------+       +-----------------------+
| Python Load Generator |<------| LoadGen ConfigMap     |
| (Deployment: 1 pod)   |       | (interval, duration)  |
+-----------------------+       +-----------------------+
```

## 3. Docker image készítése

A python-app/app.py kódja az APP_MODE környezeti változótól függően vagy elindítja a Flask szervert (server), vagy elkezdi küldeni a terhelő kéréseket (load-generator), így nem kellett két külön image-et készíteni.

```bash
cd python-app
docker build --platform linux/amd64 -t szszasza/python-homework:1.0 .
docker push szszasza/python-homework:1.0

# 2.0-s verzió
docker build --platform linux/amd64 -t szszasza/python-homework:2.0 .
docker push szszasza/python-homework:2.0
```

## 4. Kubernetes telepítés

AAz erőforrások sablonként a helm/webapp/templates/ mappában vannak, és a values.yaml-ből kapják az értékeiket:

* **`python-backend` Kezdetben 2 replikával indul, /health végpontra állított readiness és liveness probe-okkal. A python-backend ClusterIP Service az 5001-es portot irányítja a konténer 5000-es portjára.Service-en (`5001`-es port) érhető el.
* **`nginx-frontend` A hivatalos nginx:alpine image-et használja, az nginx.conf és az index.html pedig a nginx-config ConfigMapből van becsatolva, így módosításkor nem kell újraépíteni az image-et. Kívülről a 31888-as NodePorton érhető el.
* **`python-load-generator` 1 replikával fut, és a load-generator-config ConfigMapből olvassa be a paramétereket.

## 5. Terhelésgenerálás

A terhelésgenerátor a ThreadPoolExecutor segítségével párhuzamosan hívja az /api/compute végpontot. A ConfigMapben állítható a kérések közötti szünet (REQUEST_INTERVAL), a számítás hossza (COMPUTE_DURATION) és az egyszerre futó szálak száma (CONCURRENT_REQUESTS).
Mivel a futó podok nem veszik át automatikusan a ConfigMap módosítását, a values.yaml átírása és a ./deploy.sh futtatása után újraindítottam a deploymentet:

```bash
kubectl rollout restart deployment/python-load-generator -n uwe3eq
```

## 6. Erőforrás-kezelés (Requests & Limits)

Minden konténer rendelkezik explicit CPU és memória kérésekkel (`requests`), valamint felső korlátokkal (`limits`) a kiszámítható ütemezés és a klaszter stabilitása érdekében:

| Komponens | CPU Request | CPU Limit | Memória Request | Memória Limit |
| :--- | :--- | :--- | :--- | :--- |
| `python-backend` | `100m` | `500m` | `128Mi` | `256Mi` |
| `nginx-frontend` | `50m` | `250m` | `64Mi` | `128Mi` |
| `python-load-generator` | `50m` | `200m` | `64Mi` | `128Mi` |

* **CPU Requests és Limits különbsége:** A request garantált minimális CPU-kapacitást foglal le a pod ütemezésekor, míg a limit egy szigorú felső korlátot szab meg.
* **CPU limit túllépése:** A Linux kernel visszafogja a konténer CPU-idejét, tehát a program lassabban fut, de nem áll le.
* **Memória limit túllépése:** A kernel azonnal leállítja a konténert, és a Kubernetes újraindítja a podot.
* **Legnagyobb CPU-fogyasztó:** Terhelés alatt a `python-backend` fogyasztja a legtöbb CPU-t.

## 7. Horizontális automatikus skálázás (HPA)

A python-hpa.yaml (autoscaling/v2) 2 és 5 replika között tartja a python-backend podokat, 50%-os átlagos CPU-cél mellett. A HPA a CPU requesthez (100m) viszonyít: ha az átlagos terhelés átlépi az 50m-et, új podokat indít (maximum 5-ig), ha pedig visszaesik a terhelés, a stabilizációs idő után visszaveszi 2-re.

**Deployment szerepe:** Kezeli az alkalmazás deklaratív frissítéseit (pl. rolling update), és felügyeli a hozzá tartozó ReplicaSetet.

**ReplicaSet szerepe:** Folyamatosan figyeli a futó podokat, és gondoskodik arról, hogy mindig az előírt számú egészséges példány fusson.

**Service szerepe:** Állandó IP-címet és DNS-nevet ad, így a podok cserélődésekor is csak az élő, egészséges podokra irányítja a forgalmat.

**Miért nem törik el az alkalmazás pod törlésekor:** A ReplicaSet azonnal érzékeli, hogy kevesebb pod fut az elvártnál, és egyből elindít helyettük újakat, miközben a Service kiveszi a törölt podot az endpointok közül.

**Mi történik a HPA replikaszámmal Python pod törlésekor:** A HPA által beállított elvárt replikaszám (desiredReplicas) nem csökken a pod törlésétől — a ReplicaSet azonnal pótolja a kiesett példányt az aktuális HPA célállapotnak megfelelően (a teszt alatt 5-re), és a HPA csak akkor csökkenti a replikaszámot, ha a CPU-terhelés tartósan 50% alá esik.

## 8. Hibatűrés és automatikus helyreállás

A hibatűrés ellenőrzéséhez kézzel töröltem egy futó python-backend podot és az nginx-frontend podot is. A Kubernetes másodperceken belül elindította helyettük a csere-podokat, a külső végpont pedig végig elérhető maradt (a konkrét kimenet a 10. fejezetben látható).

## 9. Helm telepítés és üzemeltetés

A Helm chart összefogja az összes Kubernetes sablont, és a `values.yaml` fájlban teszi paraméterezhetővé őket. A telepítést a `./deploy.sh` szkript automatizálja:

```bash
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace uwe3eq
./deploy.sh
helm status webapp -n uwe3eq
helm uninstall webapp -n uwe3eq
```

A `helm uninstall` parancs eltávolítja a chart által létrehozott összes alkalmazás-erőforrást (Deploymentek, Service-ek, ConfigMapek, HPA) az `uwe3eq` névtérből, miközben magát a névteret és az abban futó egyéb munkaterheléseket érintetlenül hagyja.

## 10. Teszteredmények és ellenőrzés

### 10.1 Klaszter erőforrások és terheléselosztás a backend podok között

Az Nginx NodePorton (`31888`) keresztül küldött kérések sikeresen elérik a Python backendet, és a válaszok váltakozva érkeznek a különböző backend podoktól:

```text
$ curl -s http://10.254.0.88:31888/api/message
{"application":"Kubernetes homework","message":"Hello from Python!"}

$ for i in {1..6}; do curl -s http://10.254.0.88:31888/api/info; done
{"hostname":"python-backend-cbc558598-65szq","version":"1.0"}
{"hostname":"python-backend-cbc558598-l65dq","version":"1.0"}
{"hostname":"python-backend-cbc558598-65szq","version":"1.0"}
{"hostname":"python-backend-cbc558598-65szq","version":"1.0"}
{"hostname":"python-backend-cbc558598-l65dq","version":"1.0"}
{"hostname":"python-backend-cbc558598-l65dq","version":"1.0"}
```

![Klaszter erőforrások és terheléselosztás](screenshots/01-frontend-loadbalance.png)

### 10.2 HPA skálázás és erőforrás-figyelés nagy terhelés alatt

A terhelésgenerátor paramétereinek megemelésekor (10 párhuzamos kérés, 10 másodperces számítási idő) a CPU-kihasználtság 50% fölé emelkedett, így a HPA 2-ről 5 replikára skálázta fel a `python-backend` podokat:

```text
$ kubectl get hpa -n uwe3eq -w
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
```

![HPA skálázás és kubectl top pods](screenshots/02-hpa-scale-up.png)

### 10.3 Hibatűrés (Podok törlése és automatikus helyreállás)

Egy Python backend pod és az Nginx frontend pod kézi törlése után a Kubernetes azonnal új podokat indított helyettük:

```text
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
```

![Pod törlés és automatikus helyreállás](screenshots/03-pod-recovery.png)

### 10.4 Rolling Update a 2.0-s verzióra és visszaskálázás

A `values.yaml` fájlban a Docker image verzióját `2.0`-ra módosítva és a `./deploy.sh` szkriptet lefuttatva a frissítés leállás nélkül lezajlott, amit az új végpont-válaszok is igazoltak:

```text
$ kubectl rollout status deployment/python-backend -n uwe3eq
deployment "python-backend" successfully rolled out

$ curl -s http://10.254.0.88:31888/api/message
{"application":"Kubernetes homework","message":"Hello from Python v2.0!"}

$ curl -s http://10.254.0.88:31888/api/info
{"hostname":"python-backend-8484fd777d-gvkbp","version":"2.0"}
```

![Rolling Update a 2.0-s verzióra](screenshots/04-rolling-update.png)