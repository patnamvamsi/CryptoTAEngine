FROM python:3.10-slim

WORKDIR /CryptoTAEngine

COPY requirements.txt .

RUN pip install --upgrade pip \
    && pip install numpy==1.26.4 \
    && pip install TA-Lib==0.6.8 --only-binary=:all: --no-deps \
    && pip install -r requirements.txt

COPY . .

# Set PYTHONPATH to include the app directory for module imports
ENV PYTHONPATH="/CryptoTAEngine/app:/CryptoTAEngine"

EXPOSE 8001
CMD ["uvicorn", "app.main:app", "--host=0.0.0.0", "--port=8001"]
