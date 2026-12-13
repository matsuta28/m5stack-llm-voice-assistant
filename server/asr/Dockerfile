FROM python:3.12-slim

# faster-whisper が GPU で動くには cuBLAS と cuDNN が要る(pip で入れて場所を教える)
RUN pip install --no-cache-dir faster-whisper nvidia-cublas-cu12 nvidia-cudnn-cu12
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib

COPY app.py /app/app.py
EXPOSE 50022
CMD ["python", "-u", "/app/app.py"]
