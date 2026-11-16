import React from "react";
import {
  Button as RACButton,
  ButtonProps as RACButtonProps,
  ToggleButton as RACToggleButton,
  ToggleButtonProps as RACToggleButtonProps,
  ToggleButtonGroup as RACToggleButtonGroup,
  ToggleButtonGroupProps,
  composeRenderProps,
} from "react-aria-components";
import { twMerge } from "tailwind-merge";
import { AsChildProps, Slot } from "./slot";
import { SpinnerIcon } from "./icons/outline/spinner";
import { NonFousableTooltipTarget, Tooltip, TooltipTrigger } from "./tooltip";

type Color = "accent" | "red" | "green" | "slack";

type Size = "sm" | "md" | "lg";

type Variant = "solid" | "outline" | "plain" | "link" | "unstyle";

export type ButtonStyleProps = {
  color?: Color;
  size?: Size;
  isCustomPending?: boolean;
  isIconOnly?: boolean;
  pendingLabel?: string;
  variant?: Variant;
};

export type ButtonWithAsChildProps = AsChildProps<
  RACButtonProps & {
    tooltip?: string | React.ReactElement;
    allowTooltipOnDisabled?: boolean;
  }
> &
  ButtonStyleProps;

export type ButtonProps = RACButtonProps &
  ButtonStyleProps & {
    tooltip?: string | React.ReactElement;
  };

// One style vocabulary for React Aria buttons, toggles, and links via asChild.
const buttonStyle = ({
  size = "md",
  color = "accent",
  isIconOnly,
  variant = "solid",
  isPending,
  isCustomPending,
}: ButtonStyleProps & {
  isPending?: boolean;
  isDisabled?: boolean;
  isFocusVisible?: boolean;
}) => [
  "ui-button",
  `ui-button--${variant}`,
  `ui-button--${size}`,
  `ui-button--${color}`,
  isIconOnly && "ui-button--icon",
  isPending && !isCustomPending && "is-pending",
];

export const Button = React.forwardRef<
  HTMLButtonElement,
  ButtonWithAsChildProps
>(function Button(props, ref) {
  if (props.asChild) {
    return (
      <Slot className={twMerge(buttonStyle(props))}>{props.children}</Slot>
    );
  }

  const {
    tooltip,
    allowTooltipOnDisabled,
    children,
    isCustomPending,
    pendingLabel,
    size,
    color,
    variant = "solid",
    isIconOnly,
    ...buttonProps
  } = props;

  delete buttonProps.asChild;

  const button = (
    <RACButton
      {...buttonProps}
      ref={ref}
      data-variant={variant}
      className={composeRenderProps(props.className, (className, renderProps) =>
        twMerge([
          buttonStyle({
            size,
            color,
            isIconOnly,
            variant,
            isCustomPending,
            ...renderProps,
          }),
          className,
        ]),
      )}
    >
      {(renderProps) => {
        return (
          <>
            {renderProps.isPending ? (
              <>
                <SpinnerIcon
                  aria-label={pendingLabel}
                  className={twMerge(
                    "absolute",
                    isCustomPending ? "sr-only" : "flex",
                  )}
                />
                <span
                  className="contents"
                  {...(renderProps.isPending && { "aria-hidden": true })}
                >
                  {typeof children === "function"
                    ? children(renderProps)
                    : children}
                </span>
              </>
            ) : typeof children === "function" ? (
              children(renderProps)
            ) : (
              children
            )}
          </>
        );
      }}
    </RACButton>
  );

  if (tooltip) {
    if (allowTooltipOnDisabled && buttonProps.isDisabled) {
      return (
        <TooltipTrigger>
          <NonFousableTooltipTarget>
            <div className="content">{button}</div>
          </NonFousableTooltipTarget>
          {typeof tooltip === "string" ? <Tooltip>{tooltip}</Tooltip> : tooltip}
        </TooltipTrigger>
      );
    }

    return (
      <TooltipTrigger>
        {button}
        {typeof tooltip === "string" ? <Tooltip>{tooltip}</Tooltip> : tooltip}
      </TooltipTrigger>
    );
  }

  return button;
});

export function ToggleButton(
  props: RACToggleButtonProps &
    ButtonStyleProps & {
      tooltip?: React.ReactNode;
      allowTooltipOnDisabled?: boolean;
    },
) {
  const {
    variant,
    tooltip,
    allowTooltipOnDisabled,
    size,
    isIconOnly,
    color,
    ...buttonProps
  } = props;

  const toggleButton = (
    <RACToggleButton
      {...buttonProps}
      data-variant={variant}
      className={composeRenderProps(
        props.className,
        (className, renderProps) => {
          return twMerge(
            buttonStyle({ variant, size, isIconOnly, color, ...renderProps }),
            className,
          );
        },
      )}
    />
  );

  if (tooltip) {
    if (allowTooltipOnDisabled && buttonProps.isDisabled) {
      return (
        <TooltipTrigger>
          <NonFousableTooltipTarget>
            <div className="content">{toggleButton}</div>
          </NonFousableTooltipTarget>
          {tooltip}
        </TooltipTrigger>
      );
    }

    return (
      <TooltipTrigger>
        {toggleButton}
        {tooltip}
      </TooltipTrigger>
    );
  }

  return toggleButton;
}

const buttonGroupStyle = ({
  inline,
  orientation = "horizontal",
}: {
  inline?: boolean;
  orientation?: "horizontal" | "vertical";
}) => {
  const style = {
    base: [
      "group inline-flex w-max items-center",
      "[&>*:not(:first-child):not(:last-child)]:rounded-none",
      "[&>*[data-variant=solid]:not(:first-child)]:border-s",
      "[&>*[data-variant=solid]:not(:first-child)]:border-s-[oklch(from_var(--btn-bg)_calc(l*0.85)_c_h)]",

      "[&:has([data-variant=outline])]:rounded-md",
      "[&:has([data-variant=outline])]:shadow-outline",
      "dark:[&:has([data-variant=outline])]:p-px",
      "dark:[&:has([data-variant=outline])]:bg-white/5",
      "dark:[&:has([data-variant=outline])]:rounded-[calc(var(--radius-md)+1px)]",
      "dark:[&:has([data-variant=outline])>[data-variant=outline]]:[--color-border:oklch(1_0_0_/_0.05)]",
    ],
    horizontal: [
      "[&>*:first-child]:rounded-e-none",
      "[&>*:last-child]:rounded-s-none",
      !inline && "[&:has([data-variant=outline])>*:not(:first-child)]:border-s",
    ],
    vertical: [
      "flex-col",
      "[&>*:first-child]:rounded-b-none",
      "[&>*:last-child]:rounded-t-none",
      !inline && "[&:has([data-variant=outline])>*:not(:first-child)]:border-t",
    ],
  };

  return [style.base, style[orientation]];
};

export function ToggleButtonGroup({
  inline,
  orientation = "horizontal",
  ...props
}: ToggleButtonGroupProps & {
  inline?: boolean;
  orientation?: "horizontal" | "vertical";
}) {
  return (
    <RACToggleButtonGroup
      {...props}
      data-ui="button-group"
      className={composeRenderProps(props.className, (className) =>
        twMerge(buttonGroupStyle({ inline, orientation }), className),
      )}
    />
  );
}

export function ButtonGroup({
  className,
  inline,
  orientation = "horizontal",
  ...props
}: React.JSX.IntrinsicElements["div"] & {
  inline?: boolean;
  orientation?: "horizontal" | "vertical";
}) {
  return (
    <div
      {...props}
      data-ui="button-group"
      className={twMerge(buttonGroupStyle({ inline, orientation }), className)}
    />
  );
}
