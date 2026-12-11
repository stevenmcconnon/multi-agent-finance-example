FROM golang:1.25 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go ./
# A static binary needs no C library, so the final image can carry nothing but the binary.
RUN CGO_ENABLED=0 go build -trimpath -o /ledger .

# Distroless "nonroot" has no shell and runs as an unprivileged user.
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /ledger /ledger
EXPOSE 8090
USER nonroot:nonroot
ENTRYPOINT ["/ledger"]
