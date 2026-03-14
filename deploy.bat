@echo off
setlocal

echo =========================================
echo   Quant Trading Bot Deploy Script
echo =========================================

REM 1. 기존 서비스 삭제 (없어도 계속 진행)
echo.
echo [1/6] Deleting Cloud Run services...
gcloud run services delete quant-trading-bot --region asia-east1 --y 2>nul
echo [1/6] Done

REM 2. 기존 이미지 삭제 (없어도 계속 진행)
echo.
echo [2/6] Deleting Docker images...
gcloud artifacts docker images delete asia-east1-docker.pkg.dev/deployment-489614/quant-trading/quant-trading-bot --delete-tags --quiet 2>nul
echo [2/6] Done

REM 3. Docker 이미지 빌드
echo.
echo [3/6] Building Docker image...
docker build -t gcr.io/deployment-489614/quant-trading .
if %errorlevel% neq 0 (
    echo [ERROR] 빌드 실패
    pause
    exit /b 1
)
echo [3/6] Done

REM 4. 이미지 태그
echo.
echo [4/6] Adding Image tag...
docker tag gcr.io/deployment-489614/quant-trading asia-east1-docker.pkg.dev/deployment-489614/quant-trading/quant-trading-bot
if %errorlevel% neq 0 (
    echo [ERROR] 태그 실패
    pause
    exit /b 1
)
echo [4/6] Done

REM 5. Artifact Registry 푸시
echo.
echo [5/6] Pushing image to Artifact Registry...
docker push asia-east1-docker.pkg.dev/deployment-489614/quant-trading/quant-trading-bot
if %errorlevel% neq 0 (
    echo [ERROR] 푸시 실패
    pause
    exit /b 1
)
echo [5/6] Done

REM 6. Cloud Run 배포 (긴 명령어를 한 줄로)
echo.
echo [6/6] Deploying to Cloud Run...
gcloud run deploy quant-trading-bot --image asia-east1-docker.pkg.dev/deployment-489614/quant-trading/quant-trading-bot --region asia-east1 --max-instances 1 --memory 512Mi --timeout 60s --project deployment-489614 --update-secrets="/secrets/.env=quant-trading-bot:latest"
if %errorlevel% neq 0 (
    echo [ERROR] 배포 실패
    pause
    exit /b 1
)
echo [6/6] Done

echo.
echo =========================================
echo   배포 성공!
echo =========================================
pause
# 터미널에서 실행
curl "https://api.telegram.org/bot7524027344:AAFXStC3kyWHLZUCq7equtfuKckXq-YuEgk/setWebhook?url=https://quant-trading-bot-511464684625.asia-east1.run.app/webhook"

gcloud run services update quant-trading-bot --region asia-east1 --allow-unauthenticated --project deployment-489614

gcloud firestore databases create --location=asia-east1 --type=firestore-native --project deployment-489614
gcloud projects add-iam-policy-binding deployment-489614 --member="serviceAccount:511464684625-compute@developer.gserviceaccount.com" --role="roles/datastore.user"

gcloud run services add-iam-policy-binding quant-trading-bot --region asia-east1 --member="serviceAccount:scheduler-sa@deployment-489614.iam.gserviceaccount.com" --role="roles/run.invoker" --project deployment-489614
gcloud scheduler jobs create http trade-trigger --location=asia-east1 --schedule="*/15 * * * *" --uri="https://quant-trading-bot-511464684625.asia-east1.run.app/trade" --http-method=POST --oidc-service-account-email=scheduler-sa@deployment-489614.iam.gserviceaccount.com --time-zone="Asia/Hong_Kong" --project deployment-489614
