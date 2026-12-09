FROM alpine:3.20
RUN apk add --no-cache ffmpeg bash
COPY docker/streamer.sh /usr/local/bin/streamer.sh
RUN chmod +x /usr/local/bin/streamer.sh
ENTRYPOINT ["/usr/local/bin/streamer.sh"]
