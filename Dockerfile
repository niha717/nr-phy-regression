FROM python:3.12-slim
ENV MPLBACKEND=Agg PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /lab
COPY requirements.txt pyproject.toml ./
RUN python -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu \
 && python -m pip install -r requirements.txt \
 && python -m pip install --no-deps --target .legacy sionna-no-rt==2.1.0
COPY nrqa nrqa
COPY tests tests
COPY data data
COPY scripts scripts
COPY evidence/cpu.json evidence/cpu.json
CMD ["bash", "scripts/verify.sh"]
