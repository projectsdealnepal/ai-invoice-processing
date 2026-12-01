FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml README.md ./
COPY invoiceflow ./invoiceflow
COPY data ./data
COPY samples ./samples
COPY tests/fixtures ./tests/fixtures
RUN pip install --no-cache-dir .
EXPOSE 8501
CMD ["streamlit", "run", "invoiceflow/review_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
