FROM python:3.12-alpine
COPY allowproxy.py /usr/local/bin/allowproxy
USER nobody
EXPOSE 3128
CMD ["python3", "-u", "/usr/local/bin/allowproxy"]
