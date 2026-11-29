# Halo-Atlas

Native PebbleOS binary compatibility runtime and local developer harness for running unmodified Pebble applications on Brilliant Labs Halo.

## Language

**Watchapp**:
A packaged `.pbw` application targeting PebbleOS, bundling an executable binary, optional resources, metadata, and an optional companion script.
_Avoid_: Pebble app, watch binary, applet

**Pebble Protocol**:
The framed binary wire protocol spoken between the PebbleOS runtime and an attached companion client.
_Avoid_: custom bridge protocol, watch wire format

**Dictionary**:
Pebble's typed collection of integer-keyed tuples carried inside an `AppMessage` or synchronized via `AppSync`.
_Avoid_: tuple map, KV payload

**AppMessage**:
A transactional, UUID-scoped `Dictionary` exchange (`PUSH` with `ACK` or `NACK`) between a running Watchapp and a companion client over Pebble Protocol.
_Avoid_: JS packet, dict message

**PebbleKit JS Companion**:
The host-side JavaScript environment that runs a Watchapp's bundled `pebble-js-app.js` script to provide network access, geolocation, storage, and user configuration.
_Avoid_: JS bridge, phone script

**AppSync**:
A **Watchapp**-owned **Dictionary** state cache kept synchronized with a companion client over **AppMessage**.
_Avoid_: sync buffer, state bridge

**AppRunState**:
A **Pebble Protocol** lifecycle signal announcing when a **Watchapp** starts or stops running to an attached companion client.
_Avoid_: app lifecycle event, ready signal

**Jump Table**:
The fixed-slot PebbleOS function table patched into a **Watchapp** at load time so its SDK calls resolve to runtime services.
_Avoid_: syscall vector, import table, shim array

**PDC**:
A Pebble Draw Command vector graphic resource representing either a single scalable vector image or a timed multi-frame vector animation.
_Avoid_: vector icon file, draw list, SVG asset
