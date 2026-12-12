FROM ghcr.io/home-assistant/base:latest

RUN apk add --no-cache python3

# Home Assistant builds this Dockerfile from the app directory. The bundled
# copy keeps this a one-repository install without a separate image registry.
COPY custom_components/tuya_ipc_p2p /opt/aosu/custom_components/tuya_ipc_p2p
COPY aosu_camera_app/server.py /app/server.py
COPY aosu_camera_app/install_component.py /app/install_component.py
COPY aosu_camera_app/run.sh /app/run.sh

RUN mkdir -p /config/custom_components /data

CMD ["/bin/sh", "/app/run.sh"]
