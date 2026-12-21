.PHONY: all clean

include $(PROJ_HOME)/src/app_defs.mk

TARGET := plane_wave_capture
SRCS := plane_wave_capture.cpp
OBJS := $(SRCS:.cpp=.o)
DEPS := $(OBJS:.o=.o.d)

CXXINCPATH += $(APP_INC_CORE) $(APP_INC_UI) -I$(PROJ_HOME)/src/ex/native/btcc
LIBS = $(APP_CORE_LIBS) $(APP_DEP_LIBS) $(APP_UI_LIBS)
LIBDIR += $(APP_LIBDIR)

all: $(TARGET)

$(TARGET): $(OBJS)
	$(CXX) -o $@ $(OBJS) $(CXXLP) $(LIBDIR) $(LIBS)

%.o: %.cpp
	$(CXX) -c -MMD -MF $@.d -MT $@ $(CXXDBG) $(SHAREDEFS) $(CXXDEFS) $(CXXINCPATH) $< -o $@

-include $(DEPS)

clean:
	rm -f $(TARGET) *.o *.o.d

