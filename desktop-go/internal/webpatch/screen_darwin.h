#pragma once
#include <stdbool.h>

typedef struct {
    double x, y, w, h;
    char name[128];
} TowerScreen;

TowerScreen towerScreenNamed(const char *name);
TowerScreen towerScreenAt(double x, double y);

typedef struct {
    double x, y, w, h;
} TowerRect;

// 小球要不要让开时看到的；没有的框宽是 0
typedef struct {
    double x, y;
    bool busy, trusted;
    TowerRect typing, control, chrome;
} TowerDodgeSeen;
