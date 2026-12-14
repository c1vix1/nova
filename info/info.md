# Info



## idea

A esp32( waveshare driver board ) is connected to a raw eink display(via pfc connector) and displays a overview provided by server. the "server" is THIS repo. DO NOT WRITE CODE FOR ESP32 HERE
This code is for the SERVER.

### components

A API thing
\components contains all the "apis" and should be called by components.py

Needed components:
    - google classroom (via a playwright bot) DONE
    - google calender (via google API and API key from .env file)
    - home assistant (via py homeassistant_api) Need to finish

### Features

    - timer feature
    - control server's volume
    - a way to store what to do (a task manager)
    - stop me from procrastinating
    - a modern GUI

## Basic structure

server (my computer) -> client (esp32) via Bluetooth
            Task Data (only when needed)
            calender
            Time
